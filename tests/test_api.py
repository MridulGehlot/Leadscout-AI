import csv
import io
import tempfile
import unittest
from pathlib import Path

import auth
import database
from fastapi.testclient import TestClient
from app import app


class ReactApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database_path = database.DB_PATH
        self.previous_auth_path = auth.AUTH_DB_PATH
        self.previous_workspace_dir = database.WORKSPACE_DIR
        database.DB_PATH = str(Path(self.temp_dir.name) / "legacy.db")
        auth.AUTH_DB_PATH = str(Path(self.temp_dir.name) / "auth.db")
        database.WORKSPACE_DIR = str(Path(self.temp_dir.name) / "workspaces")
        auth.init_auth_db()
        database.init_db()
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        database.DB_PATH = self.previous_database_path
        auth.AUTH_DB_PATH = self.previous_auth_path
        database.WORKSPACE_DIR = self.previous_workspace_dir
        self.temp_dir.cleanup()

    def register(self, email="react-user@example.com"):
        token = self.client.get("/api/auth/csrf").json()["csrf_token"]
        return self.client.post(
            "/api/auth/register",
            headers={"X-CSRF-Token": token},
            json={
                "email": email,
                "password": "ReactFrontendPassword9",
                "password_confirmation": "ReactFrontendPassword9",
            },
        )

    def test_api_auth_csrf_and_workspace_isolation(self):
        unauthenticated = self.client.get("/api/dashboard")
        self.assertEqual(unauthenticated.status_code, 401)
        self.assertEqual(unauthenticated.json()["detail"], "Authentication required")
        cors_response = self.client.get(
            "/api/auth/me", headers={"Origin": "http://localhost:5173"}
        )
        self.assertEqual(
            cors_response.headers.get("access-control-allow-origin"),
            "http://localhost:5173",
        )
        preflight = self.client.options(
            "/api/auth/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-csrf-token",
            },
        )
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(
            preflight.headers.get("access-control-allow-origin"),
            "http://localhost:5173",
        )

        token = self.client.get("/api/auth/csrf").json()["csrf_token"]
        rejected = self.client.post(
            "/api/auth/register",
            json={
                "email": "first@example.com",
                "password": "ReactFrontendPassword9",
                "password_confirmation": "ReactFrontendPassword9",
            },
        )
        self.assertEqual(rejected.status_code, 403)

        registered = self.client.post(
            "/api/auth/register",
            headers={"X-CSRF-Token": token},
            json={
                "email": "first@example.com",
                "password": "ReactFrontendPassword9",
                "password_confirmation": "ReactFrontendPassword9",
            },
        )
        self.assertEqual(registered.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").json()["email"], "first@example.com")

        csv_file = io.StringIO()
        writer = csv.writer(csv_file)
        writer.writerow(["business_name", "industry", "city"])
        writer.writerow(["First Workspace Lead", "Consulting", "Indore"])
        imported = self.client.post(
            "/api/leads/import",
            headers={"X-CSRF-Token": registered.json()["csrf_token"]},
            files={"file": ("leads.csv", csv_file.getvalue(), "text/csv")},
        )
        self.assertEqual(imported.status_code, 200)
        self.assertEqual(imported.json()["processed"], 1)
        self.assertEqual(self.client.get("/api/dashboard").json()["total"], 1)

        second = TestClient(app)
        try:
            token = second.get("/api/auth/csrf").json()["csrf_token"]
            response = second.post(
                "/api/auth/register",
                headers={"X-CSRF-Token": token},
                json={
                    "email": "second@example.com",
                    "password": "ReactFrontendPassword9",
                    "password_confirmation": "ReactFrontendPassword9",
                },
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(second.get("/api/dashboard").json()["total"], 0)
            self.assertEqual(self.client.get("/api/dashboard").json()["total"], 1)
        finally:
            second.close()

    def test_csv_export_and_campaign_flow(self):
        self.assertEqual(self.register().status_code, 200)
        csrf = self.client.get("/api/auth/me").headers.get("x-csrf-token")
        csrf = csrf or self.client.get("/api/auth/csrf").json()["csrf_token"]

        imported = self.client.post(
            "/api/leads/import",
            headers={"X-CSRF-Token": csrf},
            files={
                "file": (
                    "leads.csv",
                    "business_name,industry,city\nExport Example,Consulting,Indore\n",
                    "text/csv",
                )
            },
        )
        self.assertEqual(imported.status_code, 200)
        dashboard = self.client.get("/api/dashboard?q=Export")
        lead_id = dashboard.json()["leads"][0]["id"]

        export = self.client.get("/api/leads/export?q=Export")
        self.assertEqual(export.status_code, 200)
        self.assertIn("Export Example", export.text)
        self.assertEqual(export.headers["content-type"], "text/csv; charset=utf-8")

        campaign = self.client.post(
            "/api/campaigns",
            headers={"X-CSRF-Token": csrf},
            json={"name": "Frontend test", "channel": "email", "lead_ids": [lead_id]},
        )
        self.assertEqual(campaign.status_code, 200)
        detail = self.client.get(f"/api/campaigns/{campaign.json()['id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["campaign"]["name"], "Frontend test")
        lead = detail.json()["campaign"]["leads"][0]
        updated = self.client.put(
            f"/api/campaigns/{campaign.json()['id']}/drafts/{lead['lead_id']}",
            headers={"X-CSRF-Token": csrf},
            json={"subject": "Updated subject", "message": "Updated draft message with enough content.", "status": "approved"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["status"], "draft")
        approved = self.client.put(
            f"/api/campaigns/{campaign.json()['id']}/drafts/{lead['lead_id']}",
            headers={"X-CSRF-Token": csrf},
            json={"subject": "Updated subject", "message": "Updated draft message with enough content.", "status": "approved"},
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "approved")


if __name__ == "__main__":
    unittest.main()