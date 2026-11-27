import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from fastapi.testclient import TestClient
from graph import run_pipeline


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.previous_db_path = database.DB_PATH
        database.DB_PATH = str(Path(cls.temp_dir.name) / "test-leads.db")
        database.init_db()

        import app

        cls.app_module = app
        cls.client = TestClient(app.app)

    @classmethod
    def tearDownClass(cls):
        database.DB_PATH = cls.previous_db_path
        cls.temp_dir.cleanup()

    def setUp(self):
        conn = database.get_connection()
        conn.execute("DELETE FROM knowledge_edges")
        conn.execute("DELETE FROM opportunity_hypotheses")
        conn.execute("DELETE FROM market_signals")
        conn.execute("DELETE FROM lead_score_history")
        conn.execute("DELETE FROM evaluation_runs")
        conn.execute("DELETE FROM product_profiles")
        conn.execute("DELETE FROM campaigns")
        conn.execute("DELETE FROM leads")
        conn.commit()
        conn.close()

    @staticmethod
    def csv_content(count=30):
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["business_name", "industry", "city", "company_size", "address", "phone", "website"]
        )
        for index in range(count):
            writer.writerow(
                [
                    f"Test Business {index}",
                    "Dental Clinic",
                    "Lahore",
                    "small",
                    f"{index} Main Street",
                    f"+92-42-{index:07d}",
                    "",
                ]
            )
        return output.getvalue()

    def test_import_paginates_and_stage_updates_preserve_on_reimport(self):
        response = self.client.post(
            "/leads/import",
            files={"file": ("leads.csv", self.csv_content(), "text/csv")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Processed 30 leads", response.text)
        self.assertEqual(database.count_leads(), 30)
        first_lead = next(
            lead
            for lead in database.get_leads_by_stage()
            if lead["business_name"] == "Test Business 0"
        )
        self.assertEqual(
            json.loads(first_lead["state_json"])["crm_stage"], "New Lead"
        )

        second_page = self.client.get("/?page=2")
        self.assertEqual(second_page.status_code, 200)
        self.assertIn("Page 2 of 2", second_page.text)

        lead = database.get_leads_by_stage(limit=1)[0]
        database.upsert_lead(
            {
                "business_name": lead["business_name"],
                "industry": lead["industry"],
                "city": lead["city"],
                "lead_score": {"score": 92, "reasons": ["Strong fit"]},
                "profile": {"services": ["Existing research"]},
            }
        )
        stage_response = self.client.post(
            f"/leads/{lead['id']}/stage",
            data={"stage": "Contacted"},
        )
        self.assertEqual(stage_response.status_code, 200)
        self.assertIn("CRM stage updated", stage_response.text)

        duplicate = (
            "business_name,industry,city,address\n"
            "Test Business 0,Dental Clinic,Lahore,Updated address\n"
        )
        self.client.post(
            "/leads/import",
            files={"file": ("leads.csv", duplicate, "text/csv")},
        )
        self.assertEqual(database.count_leads(), 30)
        updated_lead = next(
            lead
            for lead in database.get_leads_by_stage()
            if lead["business_name"] == "Test Business 0"
        )
        self.assertEqual(updated_lead["crm_stage"], "Contacted")
        self.assertEqual(updated_lead["address"], "Updated address")
        self.assertEqual(updated_lead["lead_score"], 92)
        snapshot = json.loads(updated_lead["state_json"])
        self.assertEqual(snapshot["crm_stage"], "Contacted")
        self.assertEqual(snapshot["profile"]["services"], ["Existing research"])

    def test_import_rejects_csv_without_required_columns(self):
        response = self.client.post(
            "/leads/import",
            files={"file": ("invalid.csv", "name,city\nClinic,Lahore\n", "text/csv")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("missing required columns", response.text.lower())
        self.assertEqual(database.count_leads(), 0)

    def test_dashboard_export_uses_filters_and_formula_safe_cells(self):
        response = self.client.post(
            "/leads/import",
            files={
                "file": (
                    "leads.csv",
                    "business_name,industry,city\n=CMD(),Restaurant,Lahore\nSafe Cafe,Cafe,Karachi\n",
                    "text/csv",
                )
            },
        )
        self.assertIn("Processed 2 leads", response.text)

        exported = self.client.get("/leads/export?q=Lahore")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("text/csv", exported.headers["content-type"])
        self.assertIn("filename=\"leadscout-leads.csv\"", exported.headers["content-disposition"])
        self.assertIn("'=CMD()", exported.text)
        self.assertNotIn("Safe Cafe", exported.text)

        dashboard = self.client.get("/")
        self.assertIn("Buying signals", dashboard.text)
        self.assertIn("Lead journey", dashboard.text)
        self.assertIn("Export CSV", dashboard.text)

    def test_bulk_import_accepts_500_rows_and_rejects_501(self):
        response = self.client.post(
            "/leads/import",
            files={"file": ("leads.csv", self.csv_content(500), "text/csv")},
        )
        self.assertIn("Processed 500 leads", response.text)
        self.assertEqual(database.count_leads(), 500)

        oversized_batch = self.client.post(
            "/leads/import",
            files={"file": ("leads.csv", self.csv_content(501), "text/csv")},
        )
        self.assertIn("up to 500 CSV rows", oversized_batch.text)
        self.assertEqual(database.count_leads(), 500)

    def test_run_and_assistant_pages_render_without_api_calls(self):
        run_page = self.client.get("/run")
        assistant_page = self.client.get("/ask")
        self.assertEqual(run_page.status_code, 200)
        self.assertIn("Find new leads", run_page.text)
        self.assertEqual(assistant_page.status_code, 200)
        self.assertIn("AI assistant", assistant_page.text)

        with patch.object(self.app_module, "ask_dashboard", return_value="There are 30 leads."):
            answer = self.client.post("/ask", data={"question": "How many leads are there?"})
        self.assertEqual(answer.status_code, 200)
        self.assertIn("There are 30 leads.", answer.text)

    def test_campaigns_create_manual_drafts_and_record_outcomes(self):
        lead_id = database.upsert_lead(
            {
                "business_name": "Draft Clinic",
                "industry": "Dental Clinic",
                "city": "Lahore",
                "email": "hello@example.com",
                "website": "https://example.com",
                "buying_signals": [
                    {
                        "evidence": "the clinic offers online booking",
                        "confidence": 0.7,
                    }
                ],
            }
        )

        created = self.client.post(
            "/campaigns",
            data={
                "name": "Clinic launch",
                "channel": "email",
                "lead_ids": str(lead_id),
            },
            follow_redirects=False,
        )
        self.assertEqual(created.status_code, 303)
        campaign_id = int(created.headers["location"].split("/")[-1])
        detail = self.client.get(f"/campaigns/{campaign_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("offers online booking", detail.text)
        self.assertIn("No messages are sent automatically", detail.text)
        self.assertEqual(database.get_campaign(campaign_id)["leads"][0]["status"], "draft")

        contact = self.client.post(
            f"/campaigns/{campaign_id}/contacts/{lead_id}", follow_redirects=False
        )
        self.assertEqual(contact.status_code, 303)
        self.assertEqual(database.get_campaign(campaign_id)["leads"][0]["status"], "contacted")
        self.assertEqual(database.get_leads_by_ids([lead_id])[0]["crm_stage"], "Contacted")

        outcome = self.client.post(
            f"/analytics/leads/{lead_id}",
            data={"outcome": "won", "revenue": "1500", "notes": "Closed"},
            follow_redirects=False,
        )
        self.assertEqual(outcome.status_code, 303)
        self.assertEqual(database.get_lead_outcome(lead_id)["revenue"], 1500)
        self.assertEqual(database.get_leads_by_ids([lead_id])[0]["crm_stage"], "Won")
        self.assertIn("Tracked revenue", self.client.get("/analytics").text)

    def test_campaign_routes_reject_invalid_values_and_features_render(self):
        invalid = self.client.post(
            "/campaigns",
            data={"name": "Bad", "channel": "smtp", "lead_ids": "1"},
            follow_redirects=False,
        )
        self.assertEqual(invalid.status_code, 303)
        self.assertEqual(self.client.get("/monitoring").status_code, 200)
        self.assertEqual(self.client.get("/network").status_code, 200)
        self.assertEqual(self.client.get("/analytics").status_code, 200)

    def test_intelligence_pages_render_persisted_evidence(self):
        lead_id = database.upsert_lead(
            {
                "business_name": "Northside Dental",
                "industry": "Dental Clinic",
                "city": "Lahore",
                "website": "https://northside.example",
                "site_observations": {
                    "url": "https://northside.example",
                    "raw_text": "We are hiring new team members this spring.",
                    "observed_at": "2025-01-02T00:00:00+00:00",
                },
            }
        )
        self.app_module.refresh_market_intelligence()

        pages = {
            "/signals": "Market signals",
            "/opportunities": "Opportunity hypotheses",
            "/research": "Research gaps",
            "/evaluation": "Evaluation lab",
            f"/leads/{lead_id}": "Research completeness",
        }
        for path, expected in pages.items():
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(expected, response.text)
        opportunity_page = self.client.get("/opportunities")
        self.assertIn("https://northside.example", opportunity_page.text)

    def test_pipeline_failure_is_saved_to_the_crm(self):
        class FailingGraph:
            def invoke(self, _):
                raise RuntimeError("model initialization failed")

        with (
            patch(
                "graph.run_lead_discovery",
                return_value=[
                    {
                        "business_name": "Pipeline Failure Clinic",
                        "industry": "Dental Clinic",
                        "city": "Lahore",
                        "errors": [],
                    }
                ],
            ),
            patch("graph.build_graph", return_value=FailingGraph()),
        ):
            results = run_pipeline("Dental Clinic", "Lahore", limit=1)

        self.assertIn("model initialization failed", results[0]["errors"])
        stored = next(
            lead
            for lead in database.get_leads_by_stage()
            if lead["business_name"] == "Pipeline Failure Clinic"
        )
        self.assertIn(
            "model initialization failed",
            json.loads(stored["state_json"])["errors"],
        )

    def test_database_adds_contact_columns_to_existing_crm(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        conn = sqlite3.connect(legacy_path)
        try:
            conn.execute(
                """CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_name TEXT NOT NULL,
                    industry TEXT,
                    city TEXT,
                    website TEXT,
                    phone TEXT,
                    lead_score INTEGER,
                    crm_stage TEXT DEFAULT 'New Lead',
                    state_json TEXT,
                    created_at TEXT,
                    last_contacted_at TEXT,
                    UNIQUE(business_name, city)
                )"""
            )
            conn.commit()
        finally:
            conn.close()

        previous_path = database.DB_PATH
        try:
            database.DB_PATH = str(legacy_path)
            database.init_db()
            conn = database.get_connection()
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(leads)")}
            conn.close()
        finally:
            database.DB_PATH = previous_path

        self.assertIn("company_size", columns)
        self.assertIn("address", columns)


if __name__ == "__main__":
    unittest.main()
