"""Browser authentication and password recovery routes."""

import logging
import re
import smtplib
import sqlite3
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

import auth
from database import init_db, use_workspace_database, workspace_db_path

router = APIRouter()
logger = logging.getLogger(__name__)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


def _render(request: Request, page: str, values: dict, status_code: int = 200):
    return request.app.state.templates.TemplateResponse(
        request, page, values, status_code=status_code
    )


def _safe_next(value: str) -> str:
    parsed = urlparse(value)
    if (
        not value.startswith("/")
        or value.startswith("//")
        or parsed.scheme
        or parsed.netloc
        or "\\" in value
        or any(ord(char) < 32 for char in value)
    ):
        return "/"
    return value


def _password_error(password: str, confirmation: str) -> str | None:
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use a password with at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Passwords must be {MAX_PASSWORD_LENGTH} characters or fewer."
    if password != confirmation:
        return "The passwords do not match."
    return None


def _start_session(request: Request, user: dict) -> None:
    import secrets

    request.session.clear()
    request.session["user_id"] = user["id"]
    request.session["session_version"] = user["session_version"]
    request.session["csrf_token"] = secrets.token_urlsafe(32)


def _prepare_workspace(user_id: int) -> None:
    path = workspace_db_path(user_id)
    with use_workspace_database(path):
        init_db()


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/", notice: str = ""):
    if request.session.get("user_id"):
        return RedirectResponse("/", status_code=303)
    return _render(
        request,
        "login.html",
        {"next": _safe_next(next), "notice": notice, "error": None},
    )


@router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    email: str = Form(..., max_length=254),
    password: str = Form(..., min_length=1, max_length=MAX_PASSWORD_LENGTH),
    next: str = Form("/"),
):
    safe_next = _safe_next(next)
    user = auth.authenticate_user(email, password)
    if not user:
        return _render(
            request,
            "login.html",
            {
                "next": safe_next,
                "notice": "",
                "error": "Email or password is incorrect.",
            },
            status_code=400,
        )
    try:
        _prepare_workspace(user["id"])
    except (OSError, RuntimeError, sqlite3.Error) as error:
        logger.exception("Could not initialize the account workspace.")
        return _render(
            request,
            "login.html",
            {
                "next": safe_next,
                "notice": "",
                "error": f"Could not open your workspace: {error}",
            },
            status_code=503,
        )
    _start_session(request, user)
    return RedirectResponse(safe_next, status_code=303)


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse("/", status_code=303)
    return _render(request, "register.html", {"error": None, "email": ""})


@router.post("/register", response_class=HTMLResponse)
def register_submit(
    request: Request,
    email: str = Form(..., max_length=254),
    password: str = Form(..., min_length=1, max_length=MAX_PASSWORD_LENGTH),
    password_confirmation: str = Form(..., min_length=1, max_length=MAX_PASSWORD_LENGTH),
):
    normalized_email = email.strip().casefold()
    error = None
    if not EMAIL_PATTERN.fullmatch(normalized_email):
        error = "Enter a valid email address."
    else:
        error = _password_error(password, password_confirmation)
    if error:
        return _render(
            request,
            "register.html",
            {"error": error, "email": email},
            status_code=400,
        )

    user = auth.create_user(normalized_email, password)
    if not user:
        return _render(
            request,
            "register.html",
            {
                "error": "An account with that email already exists.",
                "email": email,
            },
            status_code=409,
        )
    try:
        _prepare_workspace(user["id"])
    except (OSError, RuntimeError, sqlite3.Error) as error:
        auth.delete_user(user["id"])
        logger.exception("Could not initialize a new account workspace.")
        return _render(
            request,
            "register.html",
            {
                "error": f"Could not create your workspace: {error}",
                "email": email,
            },
            status_code=503,
        )
    _start_session(request, user)
    return RedirectResponse("/", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login?notice=You+have+signed+out.", status_code=303)


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request):
    return _render(
        request,
        "forgot_password.html",
        {"error": None, "message": None, "email": ""},
    )


@router.post("/forgot-password", response_class=HTMLResponse)
def forgot_password_submit(request: Request, email: str = Form(..., max_length=254)):
    configuration_error = auth.smtp_configuration_error()
    if configuration_error:
        return _render(
            request,
            "forgot_password.html",
            {"error": configuration_error, "message": None, "email": email},
            status_code=503,
        )

    token = auth.create_password_reset_token(email)
    if token:
        try:
            auth.send_password_reset_email(email.strip(), token)
        except (OSError, RuntimeError, smtplib.SMTPException) as error:
            auth.discard_password_reset_token(token)
            logger.error(
                "Password-reset email delivery failed (%s): %s",
                type(error).__name__,
                error,
            )
            return _render(
                request,
                "forgot_password.html",
                {
                    "error": "Could not send the recovery email. Check SMTP configuration and retry.",
                    "message": None,
                    "email": email,
                },
                status_code=503,
            )

    return _render(
        request,
        "forgot_password.html",
        {
            "error": None,
            "message": "If that account exists, a password-reset link has been sent.",
            "email": "",
        },
    )


@router.get("/reset-password", response_class=HTMLResponse)
def reset_password_page(request: Request, token: str = ""):
    valid = auth.reset_token_is_valid(token) if token else False
    return _render(
        request,
        "reset_password.html",
        {
            "token": token,
            "error": None if valid else "This reset link is invalid or has expired.",
            "valid": valid,
        },
        status_code=200 if valid else 400,
    )


@router.post("/reset-password", response_class=HTMLResponse)
def reset_password_submit(
    request: Request,
    token: str = Form(..., min_length=20, max_length=200),
    password: str = Form(..., min_length=1, max_length=MAX_PASSWORD_LENGTH),
    password_confirmation: str = Form(..., min_length=1, max_length=MAX_PASSWORD_LENGTH),
):
    error = _password_error(password, password_confirmation)
    if error:
        return _render(
            request,
            "reset_password.html",
            {"token": token, "error": error, "valid": auth.reset_token_is_valid(token)},
            status_code=400,
        )
    if not auth.reset_password(token, password):
        return _render(
            request,
            "reset_password.html",
            {
                "token": "",
                "error": "This reset link is invalid or has expired.",
                "valid": False,
            },
            status_code=400,
        )
    return RedirectResponse(
        "/login?" + urlencode({"notice": "Password updated. Please sign in."}),
        status_code=303,
    )
