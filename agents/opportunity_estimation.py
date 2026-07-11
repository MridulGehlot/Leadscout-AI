"""
Agent 6: Opportunity Estimation

Turns each pain point into a business opportunity: "fixing X could lead to Y".
Deliberately framed as business reasoning, not a guaranteed metric - avoid
overpromising numbers you can't back up (e.g. no "will increase revenue 30%"
claims, since we have no baseline data to support that).
"""

from typing import List, Literal
from pydantic import BaseModel, Field

from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from state import LeadState, Opportunity


# --- 1. Structured output schema ---
class OpportunityItem(BaseModel):
    action: str = Field(description="A specific recommended action, e.g. 'Add online booking'")
    rationale: str = Field(
        description="Business reasoning for why this helps - qualitative, not a fabricated "
        "percentage or guaranteed metric"
    )
    estimated_impact: Literal["low", "medium", "high"]


class OpportunityOutput(BaseModel):
    opportunities: List[OpportunityItem]


# --- 2. Prompt ---
OPPORTUNITY_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a business consultant. Given a list of identified pain points "
     "for a business, translate each into a concrete opportunity: what "
     "action would address it, and why that plausibly helps the business. "
     "Use qualitative business reasoning only - never invent specific "
     "percentages, revenue figures, or guaranteed outcomes, since you have "
     "no baseline data. Merge overlapping pain points into a single "
     "opportunity where it makes sense rather than listing redundant items."),
    ("human",
     "BUSINESS: {business_name} ({industry})\n\n"
     "Pain points identified:\n{pain_points}")
])


# --- 3. LCEL chain ---
def get_opportunity_chain():
    llm = get_llm(temperature=0.3)
    structured_llm = llm.with_structured_output(OpportunityOutput)
    return OPPORTUNITY_PROMPT | structured_llm


# --- 4. Agent entry point ---
def run_opportunity_estimation(lead: LeadState) -> LeadState:
    pain_points = lead.get("pain_points", [])

    if not pain_points:
        lead["opportunities"] = []
        return lead

    chain = get_opportunity_chain()
    result: OpportunityOutput = chain.invoke({
        "business_name": lead.get("business_name"),
        "industry": lead.get("industry"),
        "pain_points": pain_points,
    })

    lead["opportunities"] = [
        Opportunity(action=o.action, rationale=o.rationale, estimated_impact=o.estimated_impact)
        for o in result.opportunities
    ]
    return lead