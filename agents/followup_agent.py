"""
Agent 11: Follow-up

Reads a lead's CRM history (stage, how long since last contact, what was
already sent) and writes a follow-up that acknowledges what's already
happened rather than repeating the original pitch.
"""

from datetime import datetime, timezone
from pydantic import BaseModel, Field

from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from state import LeadState
from database import get_connection


# --- 1. Structured output schema ---
class FollowUpOutput(BaseModel):
    message: str = Field(
        description="A short, natural follow-up message (works for email or WhatsApp). "
        "Must NOT repeat the original pitch verbatim - it should feel like a real "
        "human checking back in, referencing time passed and prior contact."
    )


# --- 2. Prompt ---
FOLLOWUP_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are writing a follow-up message to a lead who was already "
     "contacted and hasn't replied yet. Do not repeat the original pitch "
     "word-for-word - reference it briefly and add a small new angle or a "
     "gentle nudge. Keep it short (3-5 sentences), warm, no pressure "
     "tactics, no fake urgency."),
    ("human",
     "Business: {business_name}\n"
     "Current CRM stage: {crm_stage}\n"
     "Days since last contact: {days_since_contact}\n"
     "Original outreach that was sent:\n{original_outreach}\n\n"
     "Top pain points originally identified: {pain_points}")
])


# --- 3. LCEL chain ---
def get_followup_chain():
    llm = get_llm(temperature=0.6)
    structured_llm = llm.with_structured_output(FollowUpOutput)
    return FOLLOWUP_PROMPT | structured_llm


# --- 4. Helper: pull prior history from CRM ---
def _get_lead_history(business_name: str, city: str) -> dict:
    conn = get_connection()  # row_factory=sqlite3.Row set inside database.py, so rows act like dicts
    cur = conn.cursor()
    cur.execute(
        "SELECT * FROM leads WHERE business_name = ? AND city = ?",
        (business_name, city),
    )
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else {}


# --- 5. Agent entry point ---
def run_follow_up(lead: LeadState) -> LeadState:
    history = _get_lead_history(lead.get("business_name", ""), lead.get("city", ""))

    if not history or not history.get("last_contacted_at"):
        lead.setdefault("errors", []).append("Follow-up: no prior contact on record, skipping")
        return lead

    last_contacted = history["last_contacted_at"]
    if isinstance(last_contacted, str):
        last_contacted = datetime.fromisoformat(last_contacted)
    if last_contacted.tzinfo is None:
        last_contacted = last_contacted.replace(tzinfo=timezone.utc)

    days_since = (datetime.now(timezone.utc) - last_contacted).days

    chain = get_followup_chain()
    result: FollowUpOutput = chain.invoke({
        "business_name": lead.get("business_name"),
        "crm_stage": history.get("crm_stage"),
        "days_since_contact": days_since,
        "original_outreach": lead.get("outreach", {}).get("email", "N/A"),
        "pain_points": lead.get("pain_points", []),
    })

    lead["follow_up_draft"] = result.message
    return lead