"""
Agent 3: Website Audit

Proper LangChain pattern used here (and reused for every agent after this):
  1. A Pydantic model defines the exact structured output we want.
  2. A ChatPromptTemplate defines the instructions.
  3. llm.with_structured_output(Model) forces the model to return that shape
     directly - no manual json.loads, no fragile parsing.
  4. The whole thing is composed as an LCEL chain: prompt | structured_llm.
  5. The scraping step is wrapped as a @tool so it's a first-class LangChain
     tool (usable by a future ReAct-style agent, not just called directly).
"""

from typing import List, Optional
from pydantic import BaseModel, Field
import requests
from bs4 import BeautifulSoup

from langchain_core.tools import tool
from langchain_core.prompts import ChatPromptTemplate
from config import get_llm
from state import LeadState, WebsiteAudit
from web_security import fetch_public_response


# --- 1. Structured output schema ---
class WebsiteAuditOutput(BaseModel):
    has_ssl: bool = Field(description="Whether the site loads over HTTPS")
    mobile_friendly: Optional[bool] = Field(
        description="Best guess from viewport meta tag / responsive hints; null if unknown"
    )
    seo_issues: List[str] = Field(description="e.g. missing title tag, no meta description, no h1")
    performance_notes: List[str] = Field(description="e.g. large unoptimized images, no caching hints")
    accessibility_notes: List[str] = Field(description="e.g. images missing alt text, low contrast hints")
    trust_signals_present: List[str] = Field(description="e.g. testimonials, certifications, physical address")
    trust_signals_missing: List[str] = Field(description="trust signals a business like this typically needs but lacks")
    conversion_opportunities: List[str] = Field(description="concrete, specific suggestions to improve conversion")


# --- 2. Scraping tool ---
@tool
def scrape_website_technical(url: str) -> dict:
    """Fetch a website and extract technical signals relevant to a website
    audit: SSL usage, presence of viewport meta tag, title/meta description,
    image alt-text coverage, and page size."""
    result = {
        "url": url,
        "has_ssl": url.startswith("https://"),
        "has_viewport_meta": False,
        "title": None,
        "meta_description": None,
        "images_total": 0,
        "images_missing_alt": 0,
        "page_size_kb": None,
        "error": None,
    }
    try:
        resp = fetch_public_response(
            url,
            timeout=10,
            headers={"User-Agent": "LeadScoutAI/1.0 (public research)"},
        )
        result["url"] = resp.url
        result["has_ssl"] = resp.url.lower().startswith("https://")
        result["page_size_kb"] = round(len(resp.content) / 1024, 1)
        soup = BeautifulSoup(resp.text, "html.parser")

        viewport = soup.find("meta", attrs={"name": "viewport"})
        result["has_viewport_meta"] = viewport is not None

        title_tag = soup.find("title")
        result["title"] = title_tag.get_text(strip=True) if title_tag else None

        meta_desc = soup.find("meta", attrs={"name": "description"})
        result["meta_description"] = meta_desc.get("content") if meta_desc else None

        images = soup.find_all("img")
        result["images_total"] = len(images)
        result["images_missing_alt"] = sum(1 for img in images if not img.get("alt"))

    except (requests.RequestException, ValueError) as e:
        result["error"] = str(e)

    return result


# --- 3. Prompt ---
AUDIT_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a website conversion and technical auditor for local "
     "businesses. You will be given raw technical signals scraped from a "
     "site. Turn them into a structured audit. Be specific and practical, "
     "not generic - every note should point at something the business "
     "could actually go fix."),
    ("human",
     "Business: {business_name} ({industry})\n"
     "Website: {url}\n\n"
     "Technical signals:\n{signals}")
])


# --- 4. LCEL chain ---
def get_audit_chain():
    llm = get_llm(temperature=0.2)
    structured_llm = llm.with_structured_output(WebsiteAuditOutput)
    return AUDIT_PROMPT | structured_llm


# --- 5. Agent entry point ---
def run_website_audit(lead: LeadState) -> LeadState:
    url = lead.get("website")

    if not url:
        lead["audit"] = WebsiteAudit(has_website=False)
        lead.setdefault("errors", []).append("Website audit: no website on record")
        return lead

    signals = scrape_website_technical.invoke({"url": url})

    if signals.get("error"):
        lead["audit"] = WebsiteAudit(has_website=True, url=signals["url"])
        lead.setdefault("errors", []).append(f"Website audit: fetch failed - {signals['error']}")
        return lead

    chain = get_audit_chain()
    result: WebsiteAuditOutput = chain.invoke({
        "business_name": lead.get("business_name"),
        "industry": lead.get("industry"),
        "url": signals["url"],
        "signals": signals,
    })

    lead["audit"] = WebsiteAudit(
        has_website=True,
        url=signals["url"],
        has_ssl=result.has_ssl,
        mobile_friendly=result.mobile_friendly,
        seo_issues=result.seo_issues,
        performance_notes=result.performance_notes,
        accessibility_notes=result.accessibility_notes,
        trust_signals_present=result.trust_signals_present,
        trust_signals_missing=result.trust_signals_missing,
        conversion_opportunities=result.conversion_opportunities,
    )
    return lead