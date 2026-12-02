import re
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

import auth
import database
from app import app
from fastapi.testclient import TestClient


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database_path = database.DB_PATH
        self.previous_auth_path = auth.AUTH_DB_PATH
        self.previous_workspace_dir = database.WORKSPACE_DIR
        database.DB_PATH = str(Path(self.temp_dir.name) / "legacy.db")
        auth.AUTH_DB_PATH = str(Path(self.temp_dir.name) / "auth.db")
        database.WORKSPACE_DIR = str(Path(self.temp_dir.name) / "workspaces")
        database.init_db()
        database.upsert_lead(
            {
                "business_name": "Legacy Hidden Record",
                "industry": "Consulting",
                "city": "Indore",
            }
        )
        auth.init_auth_db()
        self.client = TestClient(app, raise_server_exceptions=False)

    def tearDown(self):
        self.client.close()
        database.DB_PATH = self.previous_database_path
        auth.AUTH_DB_PATH = self.previous_auth_path
        database.WORKSPACE_DIR = self.previous_workspace_dir
        self.temp_dir.cleanup()

    @staticmethod
    def csrf_token(response):
        match = re.search(r'name="_csrf" value="([^"]+)"', response.text)
        if not match:
            raise AssertionError("Page did not render a CSRF token.")
        return match.group(1)

    def register(self, email="person@example.com", password="TestPasswordForUser9"):
        page = self.client.get("/register")
        return self.client.post(
            "/register",
            data={
                "_csrf": self.csrf_token(page),
                "email": email,
                "password": password,
                "password_confirmation": password,
            },
            follow_redirects=False,
        )

    def test_registration_login_logout_csrf_and_isolated_workspaces(self):
        protected = self.client.get("/", follow_redirects=False)
        self.assertEqual(protected.status_code, 303)
        self.assertTrue(protected.headers["location"].startswith("/login"))

        rejected = self.client.post(
            "/register",
            data={
                "email": "person@example.com",
                "password": "TestPasswordForUser9",
                "password_confirmation": "TestPasswordForUser9",
            },
            follow_redirects=False,
        )
        self.assertEqual(rejected.status_code, 403)

        registered = self.register()
        self.assertEqual(registered.status_code, 303)
        user = auth.authenticate_user("PERSON@example.com", "TestPasswordForUser9")
        self.assertIsNotNone(user)
        self.assertTrue(user["id"])
        connection = sqlite3.connect(auth.AUTH_DB_PATH)
        saved_hash = connection.execute(
            "SELECT password_hash FROM users WHERE id = ?", (user["id"],)
        ).fetchone()[0]
        connection.close()
        self.assertNotEqual(saved_hash, "TestPasswordForUser9")
        self.assertTrue(auth.verify_password("TestPasswordForUser9", saved_hash))

        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertNotIn("Legacy Hidden Record", dashboard.text)
        csrf = self.csrf_token(dashboard)
        imported = self.client.post(
            "/leads/import",
            data={"_csrf": csrf},
            files={
                "file": (
                    "private.csv",
                    "business_name,industry,city\nPrivate Example,Consulting,Indore\n",
                    "text/csv",
                )
            },
        )
        self.assertEqual(imported.status_code, 200)
        self.assertIn("Processed 1 leads", imported.text)
        with database.use_workspace_database(database.workspace_db_path(user["id"])):
            user_lead_id = database.get_leads_by_stage()[0]["id"]

        second = TestClient(app, raise_server_exceptions=False)
        try:
            second_register = second.get("/register")
            second_response = second.post(
                "/register",
                data={
                    "_csrf": self.csrf_token(second_register),
                    "email": "another@example.com",
                    "password": "AnotherSecurePassword9",
                    "password_confirmation": "AnotherSecurePassword9",
                },
                follow_redirects=False,
            )
            self.assertEqual(second_response.status_code, 303)
            self.assertNotIn("Private Example", second.get("/").text)
            self.assertEqual(second.get(f"/leads/{user_lead_id}").status_code, 404)
        finally:
            second.close()

        missing_csrf = self.client.post("/logout", follow_redirects=False)
        self.assertEqual(missing_csrf.status_code, 403)
        csrf = self.csrf_token(self.client.get("/"))
        signed_out = self.client.post(
            "/logout", data={"_csrf": csrf}, follow_redirects=False
        )
        self.assertEqual(signed_out.status_code, 303)
        self.assertEqual(self.client.get("/", follow_redirects=False).status_code, 303)

        login_page = self.client.get("/login")
        login = self.client.post(
            "/login",
            data={
                "_csrf": self.csrf_token(login_page),
                "email": "person@example.com",
                "password": "TestPasswordForUser9",
            },
            follow_redirects=False,
        )
        self.assertEqual(login.status_code, 303)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_password_reset_mail_link_is_single_use_and_revokes_sessions(self):
        self.assertEqual(self.register().status_code, 303)
        forgot_page = self.client.get("/forgot-password")
        smtp_context = Mock()
        smtp = Mock()
        smtp_context.__enter__ = Mock(return_value=smtp)
        smtp_context.__exit__ = Mock(return_value=False)
        with (
            patch.multiple(
                auth,
                SMTP_HOST="smtp.example.test",
                SMTP_PORT=587,
                SMTP_USERNAME="mailer",
                SMTP_PASSWORD="mail-password",
                SMTP_FROM_EMAIL="noreply@example.test",
                SMTP_STARTTLS=True,
                SMTP_USE_SSL=False,
                PUBLIC_BASE_URL="http://127.0.0.1:8000",
            ),
            patch("auth.smtplib.SMTP", return_value=smtp_context) as smtp_factory,
        ):
            request = self.client.post(
                "/forgot-password",
                data={
                    "_csrf": self.csrf_token(forgot_page),
                    "email": "person@example.com",
                },
            )
        self.assertEqual(request.status_code, 200)
        self.assertIn("If that account exists", request.text)
        smtp_factory.assert_called_once_with("smtp.example.test", 587, timeout=15)
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("mailer", "mail-password")

        message = smtp.send_message.call_args.args[0]
        reset_url = re.search(
            r"http://127\.0\.0\.1:8000/reset-password\?token=([^\s]+)",
            message.get_content(),
        ).group(0)
        token = parse_qs(urlsplit(reset_url).query)["token"][0]
        reset_page = self.client.get("/reset-password", params={"token": token})
        self.assertEqual(reset_page.status_code, 200)
        changed = self.client.post(
            "/reset-password",
            data={
                "_csrf": self.csrf_token(reset_page),
                "token": token,
                "password": "ReplacementPassword9",
                "password_confirmation": "ReplacementPassword9",
            },
            follow_redirects=False,
        )
        self.assertEqual(changed.status_code, 303)
        self.assertFalse(auth.reset_token_is_valid(token))
        self.assertIsNotNone(auth.authenticate_user("person@example.com", "ReplacementPassword9"))
        self.assertIsNone(auth.authenticate_user("person@example.com", "TestPasswordForUser9"))

        self.assertEqual(self.client.get("/", follow_redirects=False).status_code, 303)
        login_page = self.client.get("/login")
        signed_in = self.client.post(
            "/login",
            data={
                "_csrf": self.csrf_token(login_page),
                "email": "person@example.com",
                "password": "ReplacementPassword9",
            },
            follow_redirects=False,
        )
        self.assertEqual(signed_in.status_code, 303)

        reset_again = self.client.get("/reset-password", params={"token": token})
        self.assertEqual(reset_again.status_code, 400)

    def test_password_reset_tokens_expire(self):
        self.assertIsNotNone(auth.create_user("expiry@example.com", "ExpiryPassword9"))
        with patch.object(auth, "PASSWORD_RESET_TTL", timedelta(seconds=-1)):
            token = auth.create_password_reset_token("expiry@example.com")
        self.assertIsNotNone(token)
        self.assertFalse(auth.reset_token_is_valid(token))
        self.assertFalse(auth.reset_password(token, "NewExpiryPassword9"))

    def test_smtp_requires_encryption_and_configuration(self):
        with patch.multiple(auth, SMTP_HOST="", SMTP_FROM_EMAIL=""):
            self.assertIn("SMTP_HOST", auth.smtp_configuration_error())
        with patch.multiple(
            auth,
            SMTP_HOST="smtp.example.test",
            SMTP_FROM_EMAIL="noreply@example.test",
            SMTP_STARTTLS=False,
            SMTP_USE_SSL=False,
        ):
            self.assertIn("encrypted SMTP", auth.smtp_configuration_error())

        page = self.client.get("/forgot-password")
        with patch.multiple(auth, SMTP_HOST="", SMTP_FROM_EMAIL=""):
            response = self.client.post(
                "/forgot-password",
                data={
                    "_csrf": self.csrf_token(page),
                    "email": "person@example.com",
                },
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("SMTP_HOST", response.text)


if __name__ == "__main__":
    unittest.main()
