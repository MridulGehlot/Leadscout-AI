"""Evidence-led buying signals, research gaps, and lead qualification."""

import re
from datetime import datetime, timezone
from typing import Any

from state import BuyingSignal, Evidence, LeadState, Qualification

SIGNAL_RULES = (
    ("active_hiring", "growth", re.compile(r"\b(?:now hiring|we are hiring|join our team|careers|vacancies)\b", re.I)),
    ("new_location", "expansion", re.compile(r"\b(?:new location|new branch|now open|grand opening|expanded to)\b", re.I)),
    ("booking_intent", "digital_operations", re.compile(r"\b(?:book online|online booking|book an appointment|schedule online)\b", re.I)),
    ("digital_investment", "digital_operations", re.compile(r"\b(?:online store|e-commerce|digital transformation|redesigned website)\b", re.I)),
    ("recent_funding", "growth", re.compile(r"\b(?:raised funding|series [a-f]|new investment|funding round)\b", re.I)),
)


def _snippet(text: str, start: int, end: int, radius: int = 100) -> str:
    return " ".join(text[max(0, start - radius):min(len(text), end + radius)].split())


def build_lead_intelligence(lead: LeadState, website_signals: dict[str, Any]) -> LeadState:
    """Derive auditable signals and conservative qualification from observations."""
    now = datetime.now(timezone.utc).isoformat()
    evidence: list[Evidence] = []
    source = lead.get("source") or "csv"
    source_verified = source in ("google_places", "company_website")
    confidence = 0.72 if source == "google_places" else 0.4

    for field in ("business_name", "industry", "city", "phone", "address", "website"):
        value = lead.get(field)
        if value:
            evidence.append(
                Evidence(
                    claim=f"{field.replace('_', ' ').title()}: {value}",
                    source=lead.get("source_reference") or source,
                    source_type=source,
                    snippet=str(value)[:240],
                    observed_at=now,
                    verified=source_verified,
                    confidence=confidence,
                )
            )

    text = website_signals.get("raw_text", "")
    website_url = website_signals.get("url") or lead.get("website")
    if text and website_url:
        evidence.append(
            Evidence(
                claim="Business website content observed",
                source=website_url,
                source_type="company_website",
                snippet=text[:360],
                observed_at=now,
                verified=True,
                confidence=0.82,
            )
        )

    for detail in lead.get("place_evidence", []):
        evidence.append(Evidence(**detail))

    signals: list[BuyingSignal] = []
    for signal_name, category, pattern in SIGNAL_RULES:
        match = pattern.search(text)
        if match:
            signals.append(
                BuyingSignal(
                    signal=signal_name.replace("_", " ").title(),
                    category=category,
                    evidence=_snippet(text, match.start(), match.end()),
                    source=website_url or "website",
                    confidence=0.7,
                )
            )

    gaps = []
    if not lead.get("website"):
        gaps.append("Business website not found")
    if not lead.get("phone") and not lead.get("email"):
        gaps.append("No direct phone or email contact found")
    if not lead.get("address"):
        gaps.append("Business address not verified")
    if not any(item.get("verified") for item in evidence):
        gaps.append("No independent source has verified the submitted lead")
    if not text:
        gaps.append("No current website content available to evaluate")
    if not lead.get("source_confidence"):
        lead["source_confidence"] = confidence
    lead["evidence"] = evidence
    lead["buying_signals"] = signals
    lead["research_gaps"] = gaps

    status = (lead.get("business_status") or "").upper()
    qualification_reasons = []
    qualification_status = "qualified"
    if status in {"CLOSED_PERMANENTLY", "PERMANENTLY_CLOSED"}:
        qualification_status = "disqualified"
        qualification_reasons.append("Source reports the business as permanently closed")
    if not lead.get("business_name") or not lead.get("city"):
        qualification_status = "disqualified"
        qualification_reasons.append("Business name or location is missing")
    if qualification_status != "disqualified" and (gaps or lead.get("errors")):
        qualification_status = "review"
        qualification_reasons.extend(gaps)

    lead["qualification"] = Qualification(
        status=qualification_status,
        reasons=qualification_reasons,
    )
    return lead


def run_lead_intelligence(lead: LeadState) -> LeadState:
    return build_lead_intelligence(lead, lead.get("site_observations", {}))


def confidence_for_lead(lead: LeadState) -> tuple[float, list[str]]:
    evidence = lead.get("evidence", [])
    verified = [item for item in evidence if item.get("verified")]
    sources = {item.get("source_type") for item in verified if item.get("source_type")}
    factors = []
    confidence = 0.2
    if verified:
        confidence += min(0.35, 0.18 * len(sources) + 0.05 * (len(verified) - 1))
        factors.append(f"{len(verified)} verified observations from {len(sources)} source types")
    if lead.get("buying_signals"):
        confidence += min(0.2, 0.08 * len(lead["buying_signals"]))
        factors.append(f"{len(lead['buying_signals'])} evidence-backed buying signals")
    if lead.get("profile"):
        confidence += 0.1
        factors.append("Business profile researched")
    if lead.get("audit", {}).get("has_website"):
        confidence += 0.1
        factors.append("Website audit completed")
    gaps = lead.get("research_gaps", [])
    if gaps:
        confidence -= min(0.3, 0.06 * len(gaps))
        factors.append(f"{len(gaps)} unresolved research gaps")
    return round(max(0.05, min(0.95, confidence)), 2), factors
