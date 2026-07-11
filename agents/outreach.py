"""
Agent 9: Outreach

Generates personalized email, LinkedIn message, and WhatsApp draft using
everything gathered so far - pain points, proposal, lead score reasons.
Each channel gets its own tone/length via the prompt, not just truncation
of the email.
"""

from typing import Optional
from pydantic import BaseModel, Field

from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from state import LeadState, OutreachDraft


# --- 1. Structured output schema ---
class OutreachOutput(BaseModel):
    email_subject: str = Field(description="Short, specific, non-spammy subject line")
    email_body: str = Field(description="3-5 short paragraphs, professional but warm, ends with a clear low-friction CTA")
    linkedin_message: str = Field(description="Under 300 characters, casual, references one specific finding")
    whatsapp_message: str = Field(description="Very short, 2-3 sentences, friendly and direct, no corporate tone")


# --- 2. Prompt ---
OUTREACH_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are writing cold outreach on behalf of a small digital consultancy "
     "to a local business owner. You have real, specific findings about "
     "their business - use them. Never sound generic or templated. Never "
     "be pushy or use fear-based language. Each channel has its own tone: "
     "email is professional-warm, LinkedIn is brief and casual, WhatsApp is "
     "very short and friendly. Reference at most 1-2 specific findings per "
     "message - don't dump the whole audit on them. Always end with a "
     "low-friction next step (e.g. a quick call), never a hard sell."),
    ("human",
     "BUSINESS: {business_name} ({industry}), {city}\n\n"
     "Key pain points: {pain_points}\n\n"
     "Proposed services: {proposal}\n\n"
     "Lead score reasons (for your context, don't quote directly): {score_reasons}")
])


# --- 3. LCEL chain ---
def get_outreach_chain():
    llm = get_llm(temperature=0.6)
    structured_llm = llm.with_structured_output(OutreachOutput)
    return OUTREACH_PROMPT | structured_llm


# --- 4. Agent entry point ---
def run_outreach(lead: LeadState) -> LeadState:
    chain = get_outreach_chain()
    result: OutreachOutput = chain.invoke({
        "business_name": lead.get("business_name"),
        "industry": lead.get("industry"),
        "city": lead.get("city"),
        "pain_points": lead.get("pain_points", []),
        "proposal": lead.get("proposal", {}),
        "score_reasons": lead.get("lead_score", {}).get("reasons", []),
    })

    email_combined = f"Subject: {result.email_subject}\n\n{result.email_body}"

    lead["outreach"] = OutreachDraft(
        email=email_combined,
        linkedin_message=result.linkedin_message,
        whatsapp_message=result.whatsapp_message,
    )
    return lead