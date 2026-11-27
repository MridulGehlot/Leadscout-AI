"""
Agent 7: Lead Scoring

Aggregates every signal collected so far (profile, audit, competitors, pain
points, opportunities) into a single 0-100 score with reasons. This score is
what the CRM and Dashboard Agent sort/filter on, so the reasons matter as
much as the number - they're what a salesperson reads before calling.
"""

from typing import List
from pydantic import BaseModel, Field, field_validator

from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from agents.intelligence import confidence_for_lead
from state import LeadState, LeadScore


# --- 1. Structured output schema ---
class LeadScoreOutput(BaseModel):
    score: int = Field(description="0-100. Higher = better outreach opportunity right now.", ge=0, le=100)
    reasons: List[str] = Field(description="Short bullet reasons behind the score, most important first")

    @field_validator("score")
    @classmethod
    def clamp_score(cls, v):
        return max(0, min(100, v))


# --- 2. Prompt ---
SCORING_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a lead qualification analyst. Score this lead from 0-100 on "
     "how good an outreach opportunity it is RIGHT NOW. Weigh these "
     "factors: (a) severity/number of pain points - more and higher-severity "
     "issues mean more reason to reach out, (b) business maturity/activity - "
     "an active, established business with real problems is a better lead "
     "than a struggling or dormant one, (c) how many opportunities exist - "
     "more concrete, addressable opportunities raise the score, (d) contact "
     "availability - a lead with no way to reach them scores lower "
     "regardless of other factors. Give short, specific reasons, not vague "
     "ones. Use only evidence in the provided research; treat missing evidence "
     "as uncertainty, not as proof that a problem exists."),
    ("human",
     "BUSINESS: {business_name} ({industry})\n\n"
     "Profile: {profile}\n\n"
     "Website audit: {audit}\n\n"
     "Buying signals: {buying_signals}\n\n"
     "Evidence: {evidence}\n\n"
     "Pain points: {pain_points}\n\n"
     "Opportunities: {opportunities}\n\n"
     "Contact info available: phone={phone}, website={website}")
])


# --- 3. LCEL chain ---
def get_scoring_chain():
    llm = get_llm(temperature=0.2)
    structured_llm = llm.with_structured_output(LeadScoreOutput)
    return SCORING_PROMPT | structured_llm


# --- 4. Agent entry point ---
def run_lead_scoring(lead: LeadState) -> LeadState:
    confidence, factors = confidence_for_lead(lead)
    qualification = lead.get("qualification", {})
    if qualification.get("status") == "disqualified":
        raw_score = 0
        score = 0
        reasons = qualification.get("reasons", ["Lead did not meet qualification criteria"])
    else:
        chain = get_scoring_chain()
        result: LeadScoreOutput = chain.invoke({
            "business_name": lead.get("business_name"),
            "industry": lead.get("industry"),
            "profile": lead.get("profile", {}),
            "audit": lead.get("audit", {}),
            "buying_signals": lead.get("buying_signals", []),
            "evidence": lead.get("evidence", []),
            "pain_points": lead.get("pain_points", []),
            "opportunities": lead.get("opportunities", []),
            "phone": lead.get("phone"),
            "website": lead.get("website"),
        })
        raw_score = result.score
        score = round(50 + (raw_score - 50) * confidence)
        reasons = list(result.reasons)
        if score != raw_score:
            reasons.append(
                f"Confidence adjustment: raw score {raw_score} -> {score} at {confidence:.0%} confidence."
            )

    lead["lead_score"] = LeadScore(
        score=score,
        raw_score=raw_score,
        confidence=confidence,
        confidence_factors=factors,
        reasons=reasons,
    )
    return lead