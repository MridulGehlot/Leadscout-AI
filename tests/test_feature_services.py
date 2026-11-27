import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests
import database
from adaptive import train_adaptive_model
from agents.lead_discovery import discover_from_google_places, enrich_google_place
from agents.dashboard_agent import execute_read_only_sql
from agents.intelligence import build_lead_intelligence
from agents.monitoring import check_monitored_websites
from campaigns import build_campaign_draft
from intelligence_service import refresh_market_intelligence
from opportunity_engine import product_fit, research_completeness


class LeadFeatureServiceTests(unittest.TestCase):
    def test_intelligence_cites_observed_signal_and_marks_gaps(self):
        lead = {
            "business_name": "Northside Dental",
            "industry": "Dental Clinic",
            "city": "Lahore",
            "source": "csv",
            "website": "https://northside.example",
        }
        result = build_lead_intelligence(
            lead,
            {
                "url": "https://northside.example",
                "raw_text": "Northside Dental now hiring. Book an appointment online.",
            },
        )

        self.assertEqual(
            [signal["signal"] for signal in result["buying_signals"]],
            ["Active Hiring", "Booking Intent"],
        )
        self.assertTrue(result["evidence"][-1]["verified"])
        self.assertEqual(result["qualification"]["status"], "review")
        self.assertIn("Business address not verified", result["research_gaps"])

    def test_closed_business_is_disqualified_and_campaign_drafts_stay_conservative(self):
        lead = {
            "business_name": "Closed Clinic",
            "industry": "Dental Clinic",
            "city": "Lahore",
            "source": "google_places",
            "business_status": "CLOSED_PERMANENTLY",
        }
        result = build_lead_intelligence(lead, {})
        self.assertEqual(result["qualification"]["status"], "disqualified")

        draft = build_campaign_draft(
            {
                "business_name": "Northside Dental",
                "industry": "Dental Clinic",
                "city": "Lahore",
                "state_json": "{}",
            },
            "email",
        )
        self.assertEqual(draft["subject"], "A growth idea for Northside Dental")
        self.assertEqual(len(draft["followups"]), 3)
        self.assertIn("[Your name]", draft["message"])
        self.assertEqual([item["status"] for item in draft["followups"]], ["draft"] * 3)

    def test_natural_language_sql_executor_is_read_only_and_limited_to_leads(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "crm.db")
            previous_path = database.DB_PATH
            database.DB_PATH = path
            try:
                database.init_db()
                database.upsert_lead(
                    {
                        "business_name": "Query Clinic",
                        "industry": "Dental Clinic",
                        "city": "Lahore",
                    }
                )
                with patch("agents.dashboard_agent.DB_PATH", path):
                    result = execute_read_only_sql(
                        "SELECT business_name FROM leads WHERE city = 'Lahore'"
                    )
                    self.assertIn("Query Clinic", result)
                    with self.assertRaises(ValueError):
                        execute_read_only_sql("DROP TABLE leads")
                    with self.assertRaises(sqlite3.DatabaseError):
                        execute_read_only_sql(
                            "WITH target AS (SELECT id FROM leads) DELETE FROM leads"
                        )
                    with self.assertRaises(sqlite3.ProgrammingError):
                        execute_read_only_sql("SELECT * FROM leads; DROP TABLE leads")
            finally:
                database.DB_PATH = previous_path

    def test_adaptive_model_waits_for_both_classes_and_six_labels(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            previous_path = database.DB_PATH
            database.DB_PATH = str(Path(temp_dir) / "adaptive.db")
            try:
                database.init_db()
                result = train_adaptive_model()
            finally:
                database.DB_PATH = previous_path
        self.assertFalse(result["trained"])
        self.assertEqual(result["sample_count"], 0)
        self.assertIn("at least 6", result["message"])

    def test_adaptive_model_trains_and_persists_scores_from_manual_outcomes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            previous_path = database.DB_PATH
            database.DB_PATH = str(Path(temp_dir) / "adaptive.db")
            try:
                database.init_db()
                lead_ids = []
                for index in range(6):
                    lead_id = database.upsert_lead(
                        {
                            "business_name": f"Outcome Clinic {index}",
                            "industry": "Dental Clinic",
                            "city": "Lahore",
                            "lead_score": {"score": 80 if index % 2 == 0 else 20, "confidence": 0.8},
                            "evidence": [{"verified": True}] if index % 2 == 0 else [],
                        }
                    )
                    lead_ids.append(lead_id)
                    database.record_lead_outcome(
                        lead_id, "won" if index % 2 == 0 else "lost"
                    )

                result = train_adaptive_model()
                self.assertTrue(result["trained"])
                self.assertEqual(result["sample_count"], 6)
                self.assertTrue(database.get_analytics()["model"])
                scores = [
                    lead["adaptive_score"]
                    for lead in database.get_leads_by_ids(lead_ids)
                ]
                self.assertTrue(all(score is not None for score in scores))
            finally:
                database.DB_PATH = previous_path

    def test_google_places_api_failures_are_reported(self):
        response = Mock()
        response.raise_for_status.side_effect = requests.HTTPError("Google denied the request")
        with (
            patch("agents.lead_discovery.GOOGLE_PLACES_API_KEY", "test-key"),
            patch("agents.lead_discovery.requests.post", return_value=response),
        ):
            with self.assertRaisesRegex(requests.HTTPError, "denied"):
                discover_from_google_places("Dentist", "Lahore", limit=1)

    def test_new_places_api_search_and_details_use_current_field_names(self):
        search_response = Mock()
        search_response.json.return_value = {
            "places": [
                {
                    "id": "place-1",
                    "displayName": {"text": "Test Clinic"},
                    "formattedAddress": "Lahore",
                    "businessStatus": "OPERATIONAL",
                }
            ]
        }
        details_response = Mock()
        details_response.json.return_value = {
            "nationalPhoneNumber": "+92 42 1234567",
            "websiteUri": "https://clinic.example",
            "rating": 4.7,
            "userRatingCount": 28,
            "businessStatus": "OPERATIONAL",
            "googleMapsUri": "https://maps.google.com/example",
        }
        with (
            patch("agents.lead_discovery.GOOGLE_PLACES_API_KEY", "test-key"),
            patch(
                "agents.lead_discovery.requests.post", return_value=search_response
            ) as search,
            patch(
                "agents.lead_discovery.requests.get", return_value=details_response
            ) as details,
        ):
            leads = discover_from_google_places("Dentist", "Lahore", limit=1)
            enriched = enrich_google_place(leads[0])

        self.assertEqual(leads[0]["business_name"], "Test Clinic")
        self.assertEqual(leads[0]["place_id"], "place-1")
        self.assertEqual(search.call_args.kwargs["headers"]["X-Goog-Api-Key"], "test-key")
        self.assertEqual(search.call_args.kwargs["json"]["textQuery"], "Dentist in Lahore")
        self.assertEqual(enriched["phone"], "+92 42 1234567")
        self.assertEqual(enriched["website"], "https://clinic.example")
        self.assertEqual(enriched["company_facts"]["userRatingCount"], 28)
        self.assertTrue(details.call_args.args[0].endswith("/places/place-1"))

    def test_monitoring_compares_successful_snapshots_and_reports_skips(self):
        leads = [
            {"id": 1, "business_name": "Changed Clinic", "website": "https://clinic.test"},
            {"id": 2, "business_name": "No Website", "website": None},
        ]
        with (
            patch("agents.monitoring.get_leads_by_stage", return_value=leads),
            patch(
                "agents.monitoring.fetch_website_signals",
                return_value={"url": "https://clinic.test", "raw_text": "Updated opening hours"},
            ),
            patch("agents.monitoring.record_website_check", return_value=True) as record,
        ):
            result = check_monitored_websites()

        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["changed"], ["Changed Clinic"])
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(record.call_args.args[0], 1)

    def test_market_intelligence_deduplicates_and_keeps_research_bounded(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            previous_path = database.DB_PATH
            database.DB_PATH = str(Path(temp_dir) / "intelligence.db")
            try:
                database.init_db()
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

                first_run = refresh_market_intelligence()
                second_run = refresh_market_intelligence()
                signals = database.get_market_signals()
                hypotheses = database.get_opportunity_hypotheses(lead_id)
                completeness = research_completeness(
                    {
                        "business_name": "Northside Dental",
                        "city": "Lahore",
                        "industry": "Dental Clinic",
                    }
                )
                fit = product_fit(
                    {"industry": None, "company_size": None, "state_json": "{}"},
                    {"description": "Workflow automation", "target_industries": ["Dental Clinic"]},
                )
            finally:
                database.DB_PATH = previous_path

        self.assertEqual(first_run["new_signals"], 1)
        self.assertEqual(second_run["new_signals"], 0)
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["source"], "https://northside.example")
        self.assertTrue(hypotheses)
        self.assertEqual(hypotheses[0]["event_source"], "https://northside.example")
        self.assertLessEqual(completeness["budget"]["planned_actions"], 2)
        self.assertLessEqual(completeness["budget"]["maximum_actions"], 2)
        self.assertLessEqual(len(completeness["next_actions"]), 2)
        self.assertGreaterEqual(fit["score"], 0)
        self.assertLessEqual(fit["score"], 100)


if __name__ == "__main__":
    unittest.main()
