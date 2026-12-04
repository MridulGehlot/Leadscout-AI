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
from threading import Event, Thread
from time import perf_counter
from typing import Callable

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


def _timed_stage(
    stage_name: str, stage: Callable[[LeadState], LeadState]
) -> Callable[[LeadState], LeadState]:
    def run(lead: LeadState) -> LeadState:
        lead_name = lead.get("business_name") or "Unknown lead"
        started = perf_counter()
        stop_heartbeat = Event()

        print(f"[pipeline] {lead_name} | {stage_name}: START", flush=True)

        def report_still_running() -> None:
            while not stop_heartbeat.wait(15):
                elapsed = perf_counter() - started
                print(
                    f"[pipeline] {lead_name} | {stage_name}: "
                    f"still running ({elapsed:.0f}s)",
                    flush=True,
                )

        heartbeat = Thread(target=report_still_running, daemon=True)
        heartbeat.start()
        try:
            result = stage(lead)
        except Exception as error:
            elapsed = perf_counter() - started
            print(
                f"[pipeline] {lead_name} | {stage_name}: FAILED after "
                f"{elapsed:.1f}s ({type(error).__name__}: {error})",
                flush=True,
            )
            raise
        else:
            elapsed = perf_counter() - started
            print(
                f"[pipeline] {lead_name} | {stage_name}: DONE in {elapsed:.1f}s",
                flush=True,
            )
            return result
        finally:
            stop_heartbeat.set()
            heartbeat.join()

    return run


# --- Build the graph ---
def build_graph():
    graph = StateGraph(LeadState)

    stages = {
        "business_research": ("Business Research", run_business_research),
        "website_audit": ("Website Audit", run_website_audit),
        "lead_intelligence": ("Lead Intelligence", run_lead_intelligence),
        "competitor_analysis": ("Competitor Analysis", run_competitor_analysis),
        "pain_point_detection": ("Pain Point Detection", run_pain_point_detection),
        "opportunity_estimation": ("Opportunity Estimation", run_opportunity_estimation),
        "lead_scoring": ("Lead Scoring", run_lead_scoring),
        "proposal_generation": ("Proposal Generation", run_proposal_generation),
        "outreach": ("Outreach Draft", run_outreach),
        "crm_update": ("CRM Update", run_crm_update),
    }
    for stage_key, (stage_name, stage) in stages.items():
        graph.add_node(stage_key, _timed_stage(stage_name, stage))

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
        discovery_started = perf_counter()
        print("[pipeline] Lead discovery: START", flush=True)
        leads = run_lead_discovery(
            industry=industry, city=city, csv_path=csv_path, limit=limit
        )
        print(
            f"[pipeline] Lead discovery: DONE in "
            f"{perf_counter() - discovery_started:.1f}s; discovered {len(leads)} "
            f"leads for '{industry}' in '{city}'.",
            flush=True,
        )

        compiled_graph = build_graph()
        for i, lead in enumerate(leads, start=1):
            lead_started = perf_counter()
            print(
                f"[pipeline] [{i}/{len(leads)}] Processing "
                f"{lead.get('business_name')}...",
                flush=True,
            )
            try:
                result = compiled_graph.invoke(lead)
                processed.append(result)
                score = result.get("lead_score", {}).get("score")
                print(
                    f"[pipeline] [{i}/{len(leads)}] Finished in "
                    f"{perf_counter() - lead_started:.1f}s; score: {score}, "
                    f"stage: {result.get('crm_stage')}",
                    flush=True,
                )
            except Exception as e:
                print(
                    f"[pipeline] [{i}/{len(leads)}] FAILED after "
                    f"{perf_counter() - lead_started:.1f}s: {e}",
                    flush=True,
                )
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