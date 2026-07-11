"""
Agent 5: Pain Point Detection

Pure reasoning agent - no new data gathering. It looks at everything
collected so far (profile, website audit, competitor comparison) and answers:
"Why might this business be losing customers?"

No tool needed here since all the raw material already exists in state;
this is a clean example of an LCEL chain doing pure synthesis.
"""

from typing import List, Literal
from pydantic import BaseModel, Field

from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from state import LeadState, PainPoint


# --- 1. Structured output schema ---
class PainPointItem(BaseModel):
    issue: str = Field(description="A specific, named problem, e.g. 'No online booking system'")
    evidence: str = Field(description="Which specific data point led to this conclusion - be concrete")
    severity: Literal["low", "medium", "high"]


class PainPointOutput(BaseModel):
    pain_points: List[PainPointItem]


# --- 2. Prompt ---
PAIN_POINT_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a sales consultant for local businesses. Given a business's "
     "profile, website audit, and competitor comparison, identify the "
     "specific reasons this business might be losing customers. Every pain "
     "point must be traceable to a concrete piece of evidence provided below "
     "- do not speculate beyond the data. Rank severity by how directly the "
     "issue likely costs the business customers or revenue."),
    ("human",
     "BUSINESS: {business_name} ({industry})\n\n"
     "Profile: {profile}\n\n"
     "Website audit: {audit}\n\n"
     "Competitor comparison: {competitors}")
])


# --- 3. LCEL chain ---
def get_pain_point_chain():
    llm = get_llm(temperature=0.3)
    structured_llm = llm.with_structured_output(PainPointOutput)
    return PAIN_POINT_PROMPT | structured_llm


# --- 4. Agent entry point ---
def run_pain_point_detection(lead: LeadState) -> LeadState:
    chain = get_pain_point_chain()
    result: PainPointOutput = chain.invoke({
        "business_name": lead.get("business_name"),
        "industry": lead.get("industry"),
        "profile": lead.get("profile", {}),
        "audit": lead.get("audit", {}),
        "competitors": lead.get("competitors", []),
    })

    lead["pain_points"] = [
        PainPoint(issue=p.issue, evidence=p.evidence, severity=p.severity)
        for p in result.pain_points
    ]
    return lead