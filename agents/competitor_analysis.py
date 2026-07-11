"""
Agent 4: Competitor Analysis

Finds 2-3 competitors in the same industry/city and compares what they offer
against what we already know about the lead (from Business Research +
Website Audit), producing a structured list of concrete advantages the
competitors have.

Pattern: same as website_audit.py -> @tool for data gathering,
ChatPromptTemplate + with_structured_output for the reasoning step.
"""

from typing import List, Optional
import requests
from pydantic import BaseModel, Field

from langchain_core.tools import tool
from langchain_core.prompts import ChatPromptTemplate
from config import get_llm, GOOGLE_PLACES_API_KEY
from state import LeadState, CompetitorInsight


# --- 1. Structured output schema ---
class CompetitorComparison(BaseModel):
    competitor_name: str
    competitor_url: Optional[str] = None
    advantages_over_lead: List[str] = Field(
        description="Concrete things this competitor does that the lead's business does not "
        "(e.g. 'offers online booking', 'has 200+ Google reviews', 'live chat on site'). "
        "Only include things you can actually infer from the provided signals - do not invent."
    )


class CompetitorAnalysisOutput(BaseModel):
    competitors: List[CompetitorComparison]


# --- 2. Competitor discovery tool ---
@tool
def find_nearby_competitors(industry: str, city: str, exclude_name: str, limit: int = 3) -> list:
    """Find other businesses in the same industry and city using Google
    Places Text Search, excluding the business itself. Returns name,
    address, rating and review count for each competitor found."""
    if not GOOGLE_PLACES_API_KEY:
        return []

    query = f"{industry} in {city}"
    resp = requests.get(
        "https://maps.googleapis.com/maps/api/place/textsearch/json",
        params={"query": query, "key": GOOGLE_PLACES_API_KEY},
        timeout=15,
    )
    resp.raise_for_status()
    results = resp.json().get("results", [])

    competitors = []
    for place in results:
        name = place.get("name", "")
        if name.strip().lower() == exclude_name.strip().lower():
            continue
        competitors.append({
            "name": name,
            "address": place.get("formatted_address"),
            "rating": place.get("rating"),
            "review_count": place.get("user_ratings_total"),
            "place_id": place.get("place_id"),
        })
        if len(competitors) >= limit:
            break

    return competitors


# --- 3. Prompt ---
COMPETITOR_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a competitive analyst for local businesses. You will be given "
     "a lead's own profile/audit data and a list of nearby competitors with "
     "whatever signals are available about them (ratings, review counts). "
     "For each competitor, list concrete advantages they appear to have over "
     "the lead's business. Base every claim only on the data given - if a "
     "competitor's website data isn't available, reason only from ratings/"
     "review counts, and say so rather than inventing specifics."),
    ("human",
     "LEAD BUSINESS: {business_name}\n"
     "Lead profile: {lead_profile}\n"
     "Lead website audit: {lead_audit}\n\n"
     "NEARBY COMPETITORS (raw data):\n{competitors_raw}")
])


# --- 4. LCEL chain ---
def get_competitor_chain():
    llm = get_llm(temperature=0.3)
    structured_llm = llm.with_structured_output(CompetitorAnalysisOutput)
    return COMPETITOR_PROMPT | structured_llm


# --- 5. Agent entry point ---
def run_competitor_analysis(lead: LeadState) -> LeadState:
    competitors_raw = find_nearby_competitors.invoke({
        "industry": lead.get("industry"),
        "city": lead.get("city"),
        "exclude_name": lead.get("business_name", ""),
    })

    if not competitors_raw:
        lead["competitors"] = []
        lead.setdefault("errors", []).append(
            "Competitor analysis: no competitors found (check GOOGLE_PLACES_API_KEY)"
        )
        return lead

    chain = get_competitor_chain()
    result: CompetitorAnalysisOutput = chain.invoke({
        "business_name": lead.get("business_name"),
        "lead_profile": lead.get("profile", {}),
        "lead_audit": lead.get("audit", {}),
        "competitors_raw": competitors_raw,
    })

    lead["competitors"] = [
        CompetitorInsight(
            competitor_name=c.competitor_name,
            competitor_url=c.competitor_url,
            advantages_over_lead=c.advantages_over_lead,
        )
        for c in result.competitors
    ]
    return lead