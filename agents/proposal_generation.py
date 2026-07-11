"""
Agent 8: Proposal Generation

Turns opportunities into a mini-proposal: a short list of recommended
services plus a summary paragraph. This is the last "analysis" agent before
Outreach - its output gets quoted directly in the email/LinkedIn drafts.
"""

from typing import List
from pydantic import BaseModel, Field

from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from state import LeadState, Proposal


# --- 1. Structured output schema ---
class ProposalOutput(BaseModel):
    recommended_services: List[str] = Field(
        description="Short, specific service names, e.g. 'Online booking integration', "
        "'Mobile-responsive redesign', 'Local SEO optimization'"
    )
    summary: str = Field(
        description="2-4 sentence summary written as if presenting to the business owner - "
        "confident but not salesy, grounded in the specific issues found"
    )


# --- 2. Prompt ---
PROPOSAL_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a digital consultant writing a brief proposal for a local "
     "business based on opportunities identified during an audit. Recommend "
     "3-5 specific, concrete services (not vague ones like 'improve your "
     "website' - say what specifically). Write the summary as you would "
     "actually present it to the owner: direct, respectful of their "
     "business, grounded in what was actually found."),
    ("human",
     "BUSINESS: {business_name} ({industry})\n\n"
     "Opportunities identified:\n{opportunities}\n\n"
     "Pain points identified:\n{pain_points}")
])


# --- 3. LCEL chain ---
def get_proposal_chain():
    llm = get_llm(temperature=0.4)
    structured_llm = llm.with_structured_output(ProposalOutput)
    return PROPOSAL_PROMPT | structured_llm


# --- 4. Agent entry point ---
def run_proposal_generation(lead: LeadState) -> LeadState:
    chain = get_proposal_chain()
    result: ProposalOutput = chain.invoke({
        "business_name": lead.get("business_name"),
        "industry": lead.get("industry"),
        "opportunities": lead.get("opportunities", []),
        "pain_points": lead.get("pain_points", []),
    })

    lead["proposal"] = Proposal(
        recommended_services=result.recommended_services,
        summary=result.summary,
    )
    return lead