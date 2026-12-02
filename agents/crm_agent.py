"""
Agent 10: CRM Update

Writes the current state of a lead to the CRM (SQLite for now). Stage
transitions are simple rules here; feel free to make this an LLM call later
if you want it to infer stage from email reply content.
"""

from datetime import datetime, timezone
from database import upsert_lead
from state import LeadState
from rag import index_company_content


def run_crm_update(lead: LeadState, stage: str = None) -> LeadState:
    if stage:
        lead["crm_stage"] = stage
    else:
        lead.setdefault("crm_stage", "New Lead")

    if lead["crm_stage"] in ("Contacted", "Replied", "Meeting Scheduled"):
        lead["last_contacted_at"] = datetime.now(timezone.utc).isoformat()

    lead["crm_id"] = upsert_lead(lead)
    site = lead.get("site_observations") or {}
    if lead.get("crm_id") and site.get("raw_text"):
        index_company_content(
            lead["crm_id"],
            site["raw_text"],
            site.get("url") or lead.get("website") or "company_website",
        )
    return lead