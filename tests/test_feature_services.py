import sqlite3
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests
import database
from agents.business_research import (
    BusinessResearchOutput,
    PublicDecisionMaker,
    _team_page_urls,
    run_business_research,
    verify_public_decision_makers,
)
from adaptive import train_adaptive_model
from agents.lead_discovery import (
    discover_from_csv,
    discover_from_google_places,
    enrich_google_place,
)
from agents.dashboard_agent import execute_read_only_sql
from agents.intelligence import build_lead_intelligence
from agents.lead_scoring import run_lead_scoring, score_category
from agents.monitoring import check_monitored_websites
from campaigns import build_campaign_draft
from intelligence_service import refresh_market_intelligence
from opportunity_engine import product_fit, research_completeness
from rag import (
    _hybrid_rank,
    index_company_content,
    retrieve_company_context,
    retrieve_relevant_chunks,
)
from bs4 import BeautifulSoup
from web_security import (
    _respect_request_interval,
    fetch_public_response,
    validate_public_http_url,
)


class LeadFeatureServiceTests(unittest.TestCase):
    def test_demo_csv_matches_default_indore_searches(self):
        sample_path = Path(__file__).resolve().parents[1] / "data" / "sample_leads.csv"

        for industry in ("Programming Coaching", "Malls"):
            with self.subTest(industry=industry):
                leads = discover_from_csv(
                    str(sample_path), industry=industry, city="Indore"
                )
                self.assertTrue(leads)
                self.assertTrue(all(lead["city"] == "Indore" for lead in leads))

    def test_local_rag_retrieves_relevant_chunks_and_blocks_private_urls(self):
        text = (
            "The clinic offers online booking and dental implants. "
            "Its main priority is adding a mobile appointment flow. "
            "The practice is located in Indore."
        )
        chunks = retrieve_relevant_chunks(text, "online booking appointment")
        self.assertTrue(chunks)
        self.assertTrue(any("booking" in chunk.lower() for chunk in chunks))
        with self.assertRaises(ValueError):
            validate_public_http_url("http://127.0.0.1/admin")

    def test_hybrid_rag_retrieval_is_scoped_to_the_requested_company(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            previous_path = database.DB_PATH
            database.DB_PATH = str(Path(temp_dir) / "hybrid-rag.db")
            try:
                database.init_db()
                first_id = database.upsert_lead(
                    {"business_name": "Appointment Clinic", "city": "Indore"}
                )
                second_id = database.upsert_lead(
                    {"business_name": "Diving School", "city": "Indore"}
                )
                index_company_content(
                    first_id,
                    "Online appointment scheduling is available for patients.",
                    "https://clinic.example/team",
                )
                index_company_content(
                    second_id,
                    "Scuba diving courses and equipment rentals are offered.",
                    "https://diving.example",
                )

                results = retrieve_company_context(first_id, "appointments", limit=2)
            finally:
                database.DB_PATH = previous_path

        self.assertTrue(results)
        self.assertTrue(all(result["lead_id"] == first_id for result in results))
        self.assertEqual(results[0]["source"], "https://clinic.example/team")
        self.assertIn("appointment", results[0]["content"].lower())

    def test_hybrid_rag_combines_exact_terms_and_subword_similarity(self):
        chunks = [
            "Scuba lessons and equipment rentals.",
            "Appointment scheduling is available.",
            "Appointments can be booked online.",
        ]

        ranked = _hybrid_rank("appointments", chunks, limit=3)

        self.assertEqual([index for _, index in ranked], [2, 1, 0])

    def test_public_decision_makers_require_exact_page_evidence(self):
        candidate = PublicDecisionMaker(
            name="Dr. Jane Doe",
            role="Clinic Owner",
            evidence="Dr. Jane Doe is the Clinic Owner.",
        )
        unsupported = PublicDecisionMaker(
            name="Alex Example",
            role="Managing Director",
            evidence="Alex Example is the Managing Director.",
        )
        pages = [
            {
                "url": "https://clinic.example/our-team",
                "text": "Meet Dr. Jane Doe. Dr. Jane Doe is the Clinic Owner.",
            }
        ]

        verified = verify_public_decision_makers([candidate, unsupported], pages)

        self.assertEqual(
            verified,
            [
                {
                    "name": "Dr. Jane Doe",
                    "role": "Clinic Owner",
                    "evidence": "Dr. Jane Doe is the Clinic Owner.",
                    "source": "https://clinic.example/our-team",
                }
            ],
        )

    def test_business_research_persists_only_cited_public_decision_makers(self):
        public_page = {
            "url": "https://clinic.example/our-team",
            "text": "Dr. Jane Doe is the Clinic Owner.",
        }
        chain = Mock()
        chain.invoke.return_value = BusinessResearchOutput(
            decision_makers=[
                PublicDecisionMaker(
                    name="Dr. Jane Doe",
                    role="Clinic Owner",
                    evidence="Dr. Jane Doe is the Clinic Owner.",
                ),
                PublicDecisionMaker(
                    name="Alex Example",
                    role="Managing Director",
                    evidence="Alex Example is the Managing Director.",
                ),
            ]
        )
        with (
            patch(
                "agents.business_research.fetch_website_signals",
                return_value={
                    "url": public_page["url"],
                    "raw_text": public_page["text"],
                    "public_pages": [public_page],
                },
            ),
            patch("agents.business_research.get_research_chain", return_value=chain),
        ):
            result = run_business_research(
                {
                    "business_name": "Example Clinic",
                    "industry": "Clinic",
                    "city": "Indore",
                    "website": "https://clinic.example",
                }
            )

        self.assertEqual(
            result["profile"]["decision_makers"],
            [
                {
                    "name": "Dr. Jane Doe",
                    "role": "Clinic Owner",
                    "evidence": "Dr. Jane Doe is the Clinic Owner.",
                    "source": "https://clinic.example/our-team",
                }
            ],
        )
        prompt_signals = chain.invoke.call_args.args[0]["signals"]
        self.assertNotIn(public_page["text"], str(prompt_signals["public_pages"]))

    def test_team_page_discovery_only_follows_same_host_public_pages(self):
        soup = BeautifulSoup(
            '<a href="/our-team">Our team</a>'
            '<a href="https://elsewhere.example/team">Team</a>'
            '<a href="mailto:owner@clinic.example">Owner</a>',
            "html.parser",
        )

        self.assertEqual(
            _team_page_urls(soup, "https://clinic.example/", limit=3),
            ["https://clinic.example/our-team"],
        )

    def test_public_fetch_revalidates_redirects_and_bounds_response_size(self):
        public_address = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
        ]
        allowed_by_robots = Mock()
        allowed_by_robots.can_fetch.return_value = True
        redirect = Mock(status_code=302, headers={"Location": "http://127.0.0.1/admin"})
        redirect.raw._connection.sock.getpeername.return_value = ("93.184.216.34", 80)
        with (
            patch("web_security.socket.getaddrinfo", return_value=public_address),
            patch("web_security._robots_policy", return_value=(allowed_by_robots, 0)),
            patch("web_security._respect_request_interval"),
            patch("web_security.requests.get", return_value=redirect) as get,
        ):
            with self.assertRaisesRegex(ValueError, "Private and local"):
                fetch_public_response("http://public.example")
        redirect.close.assert_called_once()
        get.assert_called_once()

        oversized = Mock(status_code=200, headers={})
        oversized.raw._connection.sock.getpeername.return_value = ("93.184.216.34", 443)
        oversized.iter_content.return_value = [b"four"]
        with (
            patch("web_security.validate_public_http_url", side_effect=lambda url: url),
            patch("web_security._robots_policy", return_value=(allowed_by_robots, 0)),
            patch("web_security._respect_request_interval"),
            patch("web_security.requests.get", return_value=oversized),
        ):
            with self.assertRaisesRegex(ValueError, "maximum size"):
                fetch_public_response("https://public.example", max_bytes=3)
        oversized.close.assert_called_once()

        private_peer = Mock(status_code=200, headers={})
        private_peer.raw._connection.sock.getpeername.return_value = ("10.0.0.8", 443)
        with (
            patch("web_security.validate_public_http_url", side_effect=lambda url: url),
            patch("web_security._robots_policy", return_value=(allowed_by_robots, 0)),
            patch("web_security._respect_request_interval"),
            patch("web_security.requests.get", return_value=private_peer),
        ):
            with self.assertRaisesRegex(ValueError, "connection resolved"):
                fetch_public_response("https://public.example")
        private_peer.close.assert_called_once()

    def test_public_fetch_obeys_robots_disallow_rules(self):
        response = Mock(
            status_code=200,
            headers={},
            text="User-agent: LeadScoutAI\nDisallow: /private\nCrawl-delay: 2",
        )
        response.iter_content.return_value = [b"robots rules"]
        response.raise_for_status.return_value = None
        public_address = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        with (
            patch("web_security.socket.getaddrinfo", return_value=public_address),
            patch("web_security._verify_public_peer"),
            patch("web_security._respect_request_interval"),
            patch("web_security.requests.get", return_value=response) as get,
        ):
            with self.assertRaisesRegex(ValueError, "disallowed by robots.txt"):
                fetch_public_response("https://robots-policy.example/private")

        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].endswith("/robots.txt"))
        self.assertTrue(get.call_args.kwargs["headers"]["User-Agent"].startswith("LeadScoutAI"))

    def test_public_fetch_paces_requests_to_the_same_host(self):
        with (
            patch("web_security.time.monotonic", side_effect=[100.0, 100.5]),
            patch("web_security.time.sleep") as sleep,
        ):
            _respect_request_interval("pacing.example", 1.0)
            _respect_request_interval("pacing.example", 1.0)

        sleep.assert_called_once_with(0.5)

    def test_lead_score_breakdown_is_consistent_and_capped(self):
        lead = {
            "business_name": "Evidence Clinic",
            "industry": "Dental Clinic",
            "qualification": {"status": "qualified"},
            "evidence": [{"verified": True} for _ in range(10)],
            "buying_signals": [{} for _ in range(5)],
            "pain_points": [{} for _ in range(5)],
            "opportunities": [{} for _ in range(5)],
            "profile": {"services": ["A", "B", "C", "D", "E", "F"]},
            "audit": {"has_website": True},
            "company_facts": {"active": True},
            "phone": "+1 555 0100",
        }

        result = run_lead_scoring(lead)
        score = result["lead_score"]

        self.assertEqual(score["score"], 100)
        self.assertEqual(score["score"], sum(score["factor_breakdown"].values()))
        self.assertLessEqual(score["score"], 100)
        self.assertEqual(score["category"], "Hot")
        self.assertEqual(
            list(score["factor_breakdown"].values()),
            [25, 25, 20, 15, 15],
        )
        self.assertEqual(
            [score_category(value) for value in (75, 74, 50, 49)],
            ["Hot", "Warm", "Warm", "Cold"],
        )

    def test_intelligence_cites_observed_signal_and_marks_gaps(self):
        lead = {
            "business_name": "Northside Dental",
            "industry": "Dental Clinic",
            "city": "Indore",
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
            "city": "Indore",
            "source": "google_places",
            "business_status": "CLOSED_PERMANENTLY",
        }
        result = build_lead_intelligence(lead, {})
        self.assertEqual(result["qualification"]["status"], "disqualified")

        draft = build_campaign_draft(
            {
                "business_name": "Northside Dental",
                "industry": "Dental Clinic",
                "city": "Indore",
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
                        "city": "Indore",
                    }
                )
                with patch("agents.dashboard_agent.DB_PATH", path):
                    result = execute_read_only_sql(
                        "SELECT business_name FROM leads WHERE city = 'Indore'"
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
                            "city": "Indore",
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
                discover_from_google_places("Dentist", "Indore", limit=1)

    def test_new_places_api_search_and_details_use_current_field_names(self):
        search_response = Mock()
        search_response.json.return_value = {
            "places": [
                {
                    "id": "place-1",
                    "displayName": {"text": "Test Clinic"},
                    "formattedAddress": "Indore",
                    "businessStatus": "OPERATIONAL",
                }
            ]
        }
        details_response = Mock()
        details_response.json.return_value = {
            "nationalPhoneNumber": "+91 731 1234567",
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
            leads = discover_from_google_places("Dentist", "Indore", limit=1)
            enriched = enrich_google_place(leads[0])

        self.assertEqual(leads[0]["business_name"], "Test Clinic")
        self.assertEqual(leads[0]["place_id"], "place-1")
        self.assertEqual(search.call_args.kwargs["headers"]["X-Goog-Api-Key"], "test-key")
        self.assertEqual(search.call_args.kwargs["json"]["textQuery"], "Dentist in Indore")
        self.assertEqual(enriched["phone"], "+91 731 1234567")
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
                        "city": "Indore",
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
                        "city": "Indore",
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
