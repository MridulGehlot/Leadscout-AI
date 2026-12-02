"""Local account storage, password hashing, reset tokens, and SMTP delivery."""

import base64
import hashlib
import hmac
import os
import secrets
import smtplib
import sqlite3
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlencode

from config import (
    AUTH_DB_PATH,
    PUBLIC_BASE_URL,
    SESSION_SECRET,
    SMTP_FROM_EMAIL,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_STARTTLS,
    SMTP_USERNAME,
    SMTP_USE_SSL,
    WORKSPACE_DIR,
)

PASSWORD_RESET_TTL = timedelta(minutes=30)
RESET_EMAIL_COOLDOWN = timedelta(minutes=1)
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_MAX_MEMORY = 128 * 1024 * 1024


def _connect() -> sqlite3.Connection:
    Path(AUTH_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(AUTH_DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_auth_db() -> None:
    connection = _connect()
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            session_version INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_reset_tokens_user
            ON password_reset_tokens(user_id);
        """
    )
    connection.commit()
    connection.close()


def _normalize_email(email: str) -> str:
    return email.strip().casefold()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=64,
        maxmem=_SCRYPT_MAX_MEMORY,
    )
    salt_value = base64.urlsafe_b64encode(salt).decode("ascii")
    digest_value = base64.urlsafe_b64encode(digest).decode("ascii")
    return (
        f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}"
        f"${salt_value}${digest_value}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, n, r, p, salt_value, digest_value = stored_hash.split("$")
        if (
            algorithm != "scrypt"
            or int(n) != _SCRYPT_N
            or int(r) != _SCRYPT_R
            or int(p) != _SCRYPT_P
        ):
            return False
        salt = base64.urlsafe_b64decode(salt_value.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_value.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
            maxmem=_SCRYPT_MAX_MEMORY,
        )
    except (ValueError, TypeError, UnicodeError):
        return False
    return hmac.compare_digest(actual, expected)


def create_user(email: str, password: str) -> dict | None:
    normalized_email = _normalize_email(email)
    password_hash = hash_password(password)
    connection = _connect()
    try:
        cursor = connection.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (normalized_email, password_hash, datetime.now(timezone.utc).isoformat()),
        )
        connection.commit()
        return {
            "id": cursor.lastrowid,
            "email": normalized_email,
            "session_version": 0,
        }
    except sqlite3.IntegrityError:
        connection.rollback()
        return None
    finally:
        connection.close()


def get_user(user_id: int) -> dict | None:
    connection = _connect()
    row = connection.execute(
        "SELECT id, email, session_version FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    connection.close()
    return dict(row) if row else None


def delete_user(user_id: int) -> None:
    connection = _connect()
    connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
    connection.commit()
    connection.close()


def authenticate_user(email: str, password: str) -> dict | None:
    connection = _connect()
    row = connection.execute(
        "SELECT id, email, password_hash, session_version FROM users WHERE email = ?",
        (_normalize_email(email),),
    ).fetchone()
    connection.close()
    if not row or not verify_password(password, row["password_hash"]):
        return None
    return {
        "id": row["id"],
        "email": row["email"],
        "session_version": row["session_version"],
    }


def create_password_reset_token(email: str) -> str | None:
    now = datetime.now(timezone.utc)
    connection = _connect()
    connection.execute("BEGIN IMMEDIATE")
    row = connection.execute(
        "SELECT id FROM users WHERE email = ?", (_normalize_email(email),)
    ).fetchone()
    if not row:
        connection.rollback()
        connection.close()
        return None

    previous = connection.execute(
        """SELECT created_at FROM password_reset_tokens
           WHERE user_id = ? ORDER BY created_at DESC LIMIT 1""",
        (row["id"],),
    ).fetchone()
    if previous:
        previous_at = datetime.fromisoformat(previous["created_at"])
        if now - previous_at < RESET_EMAIL_COOLDOWN:
            connection.rollback()
            connection.close()
            return None

    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    connection.execute(
        "DELETE FROM password_reset_tokens WHERE user_id = ?", (row["id"],)
    )
    connection.execute(
        """INSERT INTO password_reset_tokens
           (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)""",
        (
            token_hash,
            row["id"],
            now.isoformat(),
            (now + PASSWORD_RESET_TTL).isoformat(),
        ),
    )
    connection.commit()
    connection.close()
    return token


def reset_token_is_valid(token: str) -> bool:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = _connect()
    row = connection.execute(
        "SELECT expires_at FROM password_reset_tokens WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    connection.close()
    return bool(
        row
        and datetime.fromisoformat(row["expires_at"]) > datetime.now(timezone.utc)
    )


def discard_password_reset_token(token: str) -> None:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = _connect()
    connection.execute(
        "DELETE FROM password_reset_tokens WHERE token_hash = ?", (token_hash,)
    )
    connection.commit()
    connection.close()


def reset_password(token: str, new_password: str) -> bool:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)
    connection = _connect()
    connection.execute("BEGIN IMMEDIATE")
    row = connection.execute(
        "SELECT user_id, expires_at FROM password_reset_tokens WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if not row or datetime.fromisoformat(row["expires_at"]) <= now:
        connection.execute(
            "DELETE FROM password_reset_tokens WHERE token_hash = ?", (token_hash,)
        )
        connection.commit()
        connection.close()
        return False

    connection.execute(
        """UPDATE users SET password_hash = ?, session_version = session_version + 1
           WHERE id = ?""",
        (hash_password(new_password), row["user_id"]),
    )
    connection.execute(
        "DELETE FROM password_reset_tokens WHERE user_id = ?", (row["user_id"],)
    )
    connection.commit()
    connection.close()
    return True


def smtp_configuration_error() -> str | None:
    if not SMTP_HOST or not SMTP_FROM_EMAIL:
        return "Set SMTP_HOST and SMTP_FROM_EMAIL in .env to enable password recovery."
    if SMTP_USERNAME and not SMTP_PASSWORD:
        return "Set SMTP_PASSWORD when SMTP_USERNAME is configured."
    if SMTP_STARTTLS and SMTP_USE_SSL:
        return "Use either SMTP_STARTTLS or SMTP_USE_SSL, not both."
    if not SMTP_STARTTLS and not SMTP_USE_SSL:
        return "Password recovery requires encrypted SMTP (STARTTLS or SSL)."
    return None


def send_password_reset_email(email: str, token: str) -> None:
    error = smtp_configuration_error()
    if error:
        raise RuntimeError(error)

    reset_url = f"{PUBLIC_BASE_URL}/reset-password?{urlencode({'token': token})}"
    message = EmailMessage()
    message["Subject"] = "Reset your LeadScout password"
    message["From"] = SMTP_FROM_EMAIL
    message["To"] = email
    message.set_content(
        "A password reset was requested for your LeadScout account.\n\n"
        f"Use this one-time link within 30 minutes:\n{reset_url}\n\n"
        "If you did not request this, you can ignore this message."
    )

    if SMTP_USE_SSL:
        server_context = smtplib.SMTP_SSL(
            SMTP_HOST,
            SMTP_PORT,
            timeout=15,
            context=ssl.create_default_context(),
        )
    else:
        server_context = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)
    with server_context as server:
        if SMTP_STARTTLS:
            server.starttls(context=ssl.create_default_context())
        if SMTP_USERNAME:
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.send_message(message)


def get_session_secret() -> str:
    if SESSION_SECRET:
        if len(SESSION_SECRET) < 32:
            raise RuntimeError("SESSION_SECRET must contain at least 32 characters.")
        return SESSION_SECRET

    secret_path = Path(WORKSPACE_DIR).parent / ".session-secret"
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(
            str(secret_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
        )
    except FileExistsError:
        secret = secret_path.read_text(encoding="utf-8").strip()
    else:
        secret = secrets.token_urlsafe(48)
        with os.fdopen(descriptor, "w", encoding="utf-8") as secret_file:
            secret_file.write(secret)
    if len(secret) < 32:
        raise RuntimeError(f"Session secret file is invalid: {secret_path}")
    return secret
