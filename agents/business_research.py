"""
Agent 2: Business Research

Builds a profile: services, branches, reviews, social presence, tech stack,
booking system, contact methods.

Refactored to use the same LangChain pattern as every other agent:
Pydantic model + ChatPromptTemplate + with_structured_output + LCEL, instead
of manually parsing raw LLM text with json.loads (which was failing when the
model added stray text around the JSON).
"""

from typing import List, Optional
import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from datetime import datetime, timezone
from state import LeadState, BusinessProfile


# --- 1. Structured output schema ---
class SocialProfiles(BaseModel):
    instagram: Optional[str] = None
    facebook: Optional[str] = None
    linkedin: Optional[str] = None


class BusinessResearchOutput(BaseModel):
    services: List[str] = Field(default_factory=list)
    num_branches: Optional[int] = None
    google_rating: Optional[float] = None
    google_review_count: Optional[int] = None
    social_profiles: SocialProfiles = Field(default_factory=SocialProfiles)
    tech_stack: List[str] = Field(default_factory=list)
    has_booking_system: bool = False
    contact_methods: List[str] = Field(default_factory=list)


# --- 2. Website scraping (data gathering, not LLM) ---
def fetch_website_signals(url: str) -> dict:
    """Lightweight scrape: visible text sample, detected social links, and
    a couple of tech-stack hints."""
    signals = {"url": url, "raw_text": "", "social_links": [], "tech_hints": []}
    try:
        resp = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        signals["raw_text"] = soup.get_text(separator=" ", strip=True)[:3000]
        signals["url"] = resp.url
        signals["status_code"] = resp.status_code
        signals["observed_at"] = datetime.now(timezone.utc).isoformat()

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if any(s in href for s in ["instagram.com", "facebook.com", "linkedin.com", "wa.me"]):
                signals["social_links"].append(href)

        html_lower = resp.text.lower()
        if "wp-content" in html_lower:
            signals["tech_hints"].append("WordPress")
        if "shopify" in html_lower:
            signals["tech_hints"].append("Shopify")
        if "calendly" in html_lower or "booking" in html_lower:
            signals["tech_hints"].append("Booking widget detected")

    except requests.RequestException as e:
        signals["error"] = str(e)

    return signals


# --- 3. Prompt ---
RESEARCH_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a business research analyst. You will be given raw signals "
     "scraped about a local business (website text, detected links, tech "
     "hints). Build a structured profile from them. If a signal is missing "
     "or the website couldn't be reached, use empty lists/null rather than "
     "inventing specifics - never fabricate review counts, ratings, or "
     "services that aren't evidenced in the signals."),
    ("human",
     "Business name: {business_name}\n"
     "Industry: {industry}\n"
     "City: {city}\n"
     "Website: {website}\n\n"
     "Scraped signals:\n{signals}")
])


# --- 4. LCEL chain ---
def get_research_chain():
    llm = get_llm(temperature=0.2)
    structured_llm = llm.with_structured_output(BusinessResearchOutput)
    return RESEARCH_PROMPT | structured_llm


# --- 5. Agent entry point ---
def run_business_research(lead: LeadState) -> LeadState:
    website = lead.get("website")
    signals = fetch_website_signals(website) if website else {
        "raw_text": "", "social_links": [], "tech_hints": [], "note": "no website on record"
    }
    lead["site_observations"] = signals

    if signals.get("raw_text"):
        chain = get_research_chain()
        result: BusinessResearchOutput = chain.invoke({
            "business_name": lead.get("business_name"),
            "industry": lead.get("industry"),
            "city": lead.get("city"),
            "website": website or "NOT FOUND",
            "signals": signals,
        })
    else:
        result = BusinessResearchOutput()

    lead["profile"] = BusinessProfile(
        services=result.services,
        num_branches=result.num_branches,
        google_rating=result.google_rating,
        google_review_count=result.google_review_count,
        social_profiles=result.social_profiles.model_dump(),
        tech_stack=result.tech_stack,
        has_booking_system=result.has_booking_system,
        contact_methods=result.contact_methods,
    )

    if signals.get("error"):
        lead.setdefault("errors", []).append(f"Business research: website fetch failed - {signals['error']}")

    return lead