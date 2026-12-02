"""
graph.py - the actual LangGraph orchestration layer.

Design note: Lead Discovery (Agent 1) produces a LIST of leads, not a single
LeadState - so it doesn't fit as a node inside a per-lead graph. Instead:

    run_lead_discovery()  ->  list[LeadState]
    for each lead:  graph.invoke(lead)   # runs agents 2-10 on that one lead

The StateGraph itself covers agents 2 through 10 (Business Research through
CRM Update). Agent 11 (Follow-up) and Agent 12 (Dashboard) are intentionally
NOT in this graph - they're triggered later, independently, not as part of
the initial discovery-to-outreach run.
"""

from langgraph.graph import StateGraph, END
from datetime import datetime, timezone
import os
from time import perf_counter

from state import LeadState
from database import init_db, record_evaluation_run, upsert_lead
from telemetry import begin_metrics, end_metrics

from agents.lead_discovery import run_lead_discovery
from agents.business_research import run_business_research
from agents.website_audit import run_website_audit
from agents.intelligence import run_lead_intelligence
from agents.competitor_analysis import run_competitor_analysis
from agents.pain_point_detection import run_pain_point_detection
from agents.opportunity_estimation import run_opportunity_estimation
from agents.lead_scoring import run_lead_scoring
from agents.proposal_generation import run_proposal_generation
from agents.outreach import run_outreach
from agents.crm_agent import run_crm_update


# --- Build the graph ---
def build_graph():
    graph = StateGraph(LeadState)

    graph.add_node("business_research", run_business_research)
    graph.add_node("website_audit", run_website_audit)
    graph.add_node("lead_intelligence", run_lead_intelligence)
    graph.add_node("competitor_analysis", run_competitor_analysis)
    graph.add_node("pain_point_detection", run_pain_point_detection)
    graph.add_node("opportunity_estimation", run_opportunity_estimation)
    graph.add_node("lead_scoring", run_lead_scoring)
    graph.add_node("proposal_generation", run_proposal_generation)
    graph.add_node("outreach", run_outreach)
    graph.add_node("crm_update", run_crm_update)

    graph.set_entry_point("business_research")
    graph.add_edge("business_research", "website_audit")
    graph.add_edge("website_audit", "lead_intelligence")
    graph.add_edge("lead_intelligence", "competitor_analysis")
    graph.add_edge("competitor_analysis", "pain_point_detection")
    graph.add_edge("pain_point_detection", "opportunity_estimation")
    graph.add_edge("opportunity_estimation", "lead_scoring")
    graph.add_edge("lead_scoring", "proposal_generation")
    graph.add_edge("proposal_generation", "outreach")
    graph.add_edge("outreach", "crm_update")
    graph.add_edge("crm_update", END)

    return graph.compile()


# --- Full pipeline runner: discovery -> graph per lead ---
def run_pipeline(industry: str, city: str, csv_path: str = None, limit: int = 20):
    started_at = datetime.now(timezone.utc).isoformat()
    started = perf_counter()
    metrics, token = begin_metrics()
    leads = []
    processed = []
    try:
        init_db()
        leads = run_lead_discovery(
            industry=industry, city=city, csv_path=csv_path, limit=limit
        )
        print(f"Discovered {len(leads)} leads for '{industry}' in '{city}'.")

        compiled_graph = build_graph()
        for i, lead in enumerate(leads, start=1):
            print(f"[{i}/{len(leads)}] Processing {lead.get('business_name')}...")
            try:
                result = compiled_graph.invoke(lead)
                processed.append(result)
                score = result.get("lead_score", {}).get("score")
                print(f"    -> score: {score}, stage: {result.get('crm_stage')}")
            except Exception as e:
                print(f"    -> FAILED: {e}")
                lead.setdefault("errors", []).append(str(e))
                lead.setdefault("crm_stage", "New Lead")
                lead["crm_id"] = upsert_lead(lead)
                processed.append(lead)
    finally:
        end_metrics(token)
        input_rate = (os.getenv("LLM_INPUT_USD_PER_1M") or "").strip()
        output_rate = (os.getenv("LLM_OUTPUT_USD_PER_1M") or "").strip()
        cost = None
        if input_rate and output_rate:
            cost = (
                metrics["input_tokens"] * float(input_rate)
                + metrics["output_tokens"] * float(output_rate)
            ) / 1_000_000
        record_evaluation_run(
            started_at=started_at,
            leads_processed=len(processed),
            leads_failed=sum(bool(lead.get("errors")) for lead in processed),
            metrics=metrics,
            duration_ms=round((perf_counter() - started) * 1000),
            cost_usd=cost,
        )
    return processed


if __name__ == "__main__":
    # Example manual run (CSV mode):
    #   python graph.py
    results = run_pipeline(
        industry="Programming Coaching",
        city="Indore",
        csv_path="data/sample_leads.csv",
        limit=2,
    )
    print(f"\nDone. Processed {len(results)} leads.")