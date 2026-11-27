"""Evidence-bounded market signals and product-to-lead matching."""

import json
import re
from datetime import datetime, timezone
from typing import Any


SIGNAL_RULES = (
    (
        "funding",
        re.compile(r"\b(?:raised|secured|closed)\b.{0,50}\b(?:funding|investment|series [a-f])\b|\bseries [a-f]\b", re.I),
        "Recent financing may support investment or expansion, but does not confirm a specific need.",
        "Consider whether the product addresses a stated operational priority.",
    ),
    (
        "hiring",
        re.compile(r"\b(?:now hiring|we are hiring|join our team|careers|vacancies|hiring \d+)\b", re.I),
        "Hiring can indicate a change in capacity or organizational priorities.",
        "Check whether the roles relate to the problems the product addresses.",
    ),
    (
        "expansion",
        re.compile(r"\b(?:new location|new branch|grand opening|expanded to|expanding into|new office)\b", re.I),
        "Expansion can introduce new operational or coordination requirements.",
        "Check for evidence of new locations, markets, or operational complexity.",
    ),
    (
        "product_launch",
        re.compile(r"\b(?:launched|launching|introducing|announced)\b.{0,60}\b(?:product|service|platform|app|solution)\b", re.I),
        "A product launch can change demand, workflows, or service capacity.",
        "Review public product materials for needs the product could support.",
    ),
    (
        "leadership_change",
        re.compile(r"\b(?:appointed|named|joins as|joined as|new ceo|new cto|new chief)\b", re.I),
        "A leadership change may alter priorities, but does not establish a buying need.",
        "Verify the role, date, and stated priorities before outreach.",
    ),
    (
        "technology_adoption",
        re.compile(r"\b(?:migrated to|adopted|powered by|uses|implemented)\b.{0,60}\b(?:aws|azure|gcp|salesforce|hubspot|shopify|ai|cloud|kubernetes)\b", re.I),
        "Technology adoption may indicate integration or capability requirements.",
        "Verify the technology is in active use and relevant to the target product.",
    ),
    (
        "digital_transformation",
        re.compile(r"\b(?:digital transformation|automation initiative|modernizing|modernisation|modernization|digitizing)\b", re.I),
        "A stated modernization effort may indicate changing process requirements.",
        "Look for a specific workflow or system need before treating this as product fit.",
    ),
    (
        "customer_complaint",
        re.compile(r"\b(?:customers complain|customer complaints|service complaints|long wait times|frequent delays)\b", re.I),
        "A public complaint may point to a service issue, but it may be isolated or outdated.",
        "Check the original source, context, date, and whether the issue was resolved.",
    ),
    (
        "competitor_closure",
        re.compile(r"\b(?:competitor|nearby provider|rival)\b.{0,60}\b(?:closed permanently|shutting down|ceased operations)\b", re.I),
        "A competitor closure could change local supply, but does not prove demand.",
        "Independently verify the closure and confirm that it affects this company.",
    ),
    (
        "regulatory_change",
        re.compile(r"\b(?:new regulation|regulatory change|compliance deadline|new compliance rule)\b", re.I),
        "A regulatory change may create new compliance work for affected organizations.",
        "Verify jurisdiction, applicability, and effective date before drawing conclusions.",
    ),
)

COUNTER_EVIDENCE_RULES = (
    re.compile(r"\b(?:already implemented|already adopted|fully automated|in-house platform|built internally)\b", re.I),
    re.compile(r"\b(?:no longer hiring|hiring freeze|expansion cancelled|project cancelled|discontinued)\b", re.I),
    re.compile(r"\b(?:problem resolved|issue resolved|successfully completed migration)\b", re.I),
)

STOP_WORDS = {
    "about", "after", "also", "and", "are", "for", "from", "have", "into",
    "its", "more", "our", "that", "the", "their", "this", "through", "with",
    "will", "your", "company", "product", "service", "business",
}


def _words(text: str) -> set[str]:
    return {
        word for word in re.findall(r"[a-z0-9]{3,}", (text or "").casefold())
        if word not in STOP_WORDS
    }


def extract_market_signals(lead_id: int, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract auditable events from saved page text; never claims live monitoring."""
    observations = state.get("site_observations") or {}
    text = observations.get("raw_text", "")
    source = observations.get("url") or state.get("website")
    if not text or not source:
        return []

    events = []
    seen: set[tuple[str, str]] = set()
    for signal_type, pattern, implication, next_step in SIGNAL_RULES:
        for match in pattern.finditer(text):
            start = max(0, text.rfind(".", 0, match.start()) + 1)
            end = text.find(".", match.end())
            end = len(text) if end < 0 else end + 1
            evidence = " ".join(text[start:end].split())[:360]
            fingerprint = (signal_type, evidence.casefold())
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            events.append(
                {
                    "lead_id": lead_id,
                    "signal_type": signal_type,
                    "title": f"{signal_type.replace('_', ' ').title()} signal observed",
                    "description": evidence,
                    "business_implication": implication,
                    "next_step": next_step,
                    "source": source,
                    "evidence": evidence,
                    "confidence": 0.62,
                    "observed_at": observations.get("observed_at")
                    or datetime.now(timezone.utc).isoformat(),
                }
            )
    return events


def research_completeness(state: dict[str, Any]) -> dict[str, Any]:
    """Return a transparent completeness estimate and a finite next-action plan."""
    checks = [
        ("Company identity", bool(state.get("business_name") and state.get("city"))),
        ("Industry", bool(state.get("industry"))),
        ("Contact path", bool(state.get("phone") or state.get("email"))),
        ("Website", bool(state.get("website"))),
        ("Website content", bool((state.get("site_observations") or {}).get("raw_text"))),
        ("Product or service evidence", bool((state.get("profile") or {}).get("services"))),
        ("Buying signals", bool(state.get("buying_signals"))),
        ("Competitor evidence", bool(state.get("competitors"))),
    ]
    complete = sum(done for _, done in checks)
    gaps = [name for name, done in checks if not done]
    actions = {
        "Contact path": "Add a verified phone number or email.",
        "Website": "Find and verify the company's official website.",
        "Website content": "Run a manual website check from Monitoring.",
        "Product or service evidence": "Research the company website to confirm services.",
        "Buying signals": "No matching signal appears in saved website text; do not infer absence of need.",
        "Competitor evidence": "Research local competitors if a Google Places key is configured.",
    }
    next_actions = [actions[gap] for gap in gaps if gap in actions][:2]
    return {
        "percent": round(100 * complete / len(checks)),
        "checks": [{"name": name, "complete": done} for name, done in checks],
        "gaps": gaps,
        "next_actions": next_actions,
        "budget": {"maximum_actions": 2, "planned_actions": len(next_actions)},
    }


def _candidate_opportunities(signal_type: str) -> list[tuple[str, str]]:
    return {
        "funding": [
            ("Investment prioritization", "Financing may create capacity for planned investment; confirm the company's stated priorities."),
            ("Scaling operations", "Growth funding can precede operational change; no specific need is confirmed."),
        ],
        "hiring": [
            ("Team capacity and onboarding", "Hiring activity may add coordination or onboarding needs; validate role relevance."),
            ("Workflow scaling", "A growing team may need changed processes; this is a hypothesis, not a confirmed pain."),
        ],
        "expansion": [
            ("Multi-location operations", "Expansion may increase coordination needs across locations; seek corroborating evidence."),
            ("Market-entry support", "A new market may require adapted operations; applicability is unverified."),
        ],
        "product_launch": [
            ("Launch operations", "A launch may change support or fulfillment needs; the company may already have these covered."),
            ("Customer acquisition", "A new offer may need customer acquisition; validate public go-to-market evidence."),
        ],
        "leadership_change": [
            ("Strategic priority review", "New leadership can revisit priorities; no purchasing intent is implied."),
        ],
        "technology_adoption": [
            ("Integration and enablement", "Technology adoption may create integration work; confirm the stack and current gaps."),
            ("Technology optimization", "A new platform may need optimization; no technical problem is established."),
        ],
        "digital_transformation": [
            ("Process modernization", "A stated modernization effort may expose process needs; verify the affected workflow."),
        ],
        "customer_complaint": [
            ("Service experience improvement", "A complaint can indicate friction, but may be isolated or already resolved."),
        ],
        "competitor_closure": [
            ("Competitive positioning", "A competitor closure may change the market; confirm the closure and impact."),
        ],
        "regulatory_change": [
            ("Compliance readiness", "A regulation may create work for affected companies; verify applicability."),
        ],
    }.get(signal_type, [])


def infer_opportunity_hypotheses(
    event: dict[str, Any], product_profile: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Create ranked hypotheses and try to falsify them from the same evidence."""
    profile = product_profile or {}
    description = " ".join(
        [
            profile.get("description", ""),
            " ".join(profile.get("capabilities", [])),
            " ".join(profile.get("problems_solved", [])),
            " ".join(profile.get("technologies", [])),
        ]
    )
    product_terms = _words(description)
    text = event.get("evidence", "")
    counter_evidence = [
        match.group(0)
        for pattern in COUNTER_EVIDENCE_RULES
        if (match := pattern.search(text))
    ]
    candidates = []
    for opportunity, rationale in _candidate_opportunities(event["signal_type"]):
        terms = _words(f"{opportunity} {rationale}")
        overlap = len(terms & product_terms) / max(1, len(terms)) if product_terms else 0
        matched_terms = sorted(terms & product_terms)
        candidates.append(
            {
                "lead_id": event["lead_id"],
                "opportunity": opportunity,
                "rationale": rationale,
                "supporting_evidence": [text],
                "contradicting_evidence": counter_evidence,
                "confidence": round(min(0.9, event["confidence"] * (0.65 + overlap * 0.35)), 2),
                "product_match": round(min(1.0, overlap), 2) if product_terms else None,
                "matched_terms": matched_terms,
                "verdict": "contradicted" if counter_evidence else "plausible_unconfirmed",
                "recommendation": (
                    "Review the contradicting source and verify whether the issue remains."
                    if counter_evidence
                    else "Gather independent evidence before treating this as a sales need."
                ),
                "event_source": event["source"],
                "observed_at": event["observed_at"],
            }
        )
    return sorted(
        candidates,
        key=lambda item: (
            item["product_match"] if item["product_match"] is not None else item["confidence"],
            item["confidence"],
        ),
        reverse=True,
    )


def product_fit(lead: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    """Rank a lead with inspectable product, signal, and evidence components."""
    state = json.loads(lead.get("state_json") or "{}")
    product_text = " ".join(
        [
            profile.get("description", ""),
            " ".join(profile.get("capabilities", [])),
            " ".join(profile.get("problems_solved", [])),
            " ".join(profile.get("technologies", [])),
        ]
    )
    product_terms = _words(product_text)
    evidence_text = " ".join(
        [
            lead.get("industry") or "",
            lead.get("company_size") or "",
            lead.get("address") or "",
            (state.get("site_observations") or {}).get("raw_text", ""),
            " ".join(item.get("evidence", "") for item in state.get("buying_signals", [])),
        ]
    )
    evidence_terms = _words(evidence_text)
    matched_terms = sorted(product_terms & evidence_terms)
    term_fit = min(1.0, len(matched_terms) / max(1, min(5, len(product_terms) * 0.35)))

    target_industries = {item.casefold() for item in profile.get("target_industries", [])}
    industry_fit = (
        1.0 if str(lead.get("industry") or "").casefold() in target_industries
        else 0.0 if target_industries else 0.5
    )
    target_sizes = {item.casefold() for item in profile.get("target_sizes", [])}
    size_fit = (
        1.0 if str(lead.get("company_size") or "").casefold() in target_sizes
        else 0.0 if target_sizes else 0.5
    )
    signals = state.get("buying_signals", [])
    signal_fit = min(1.0, len(signals) / 2)
    verified = [item for item in state.get("evidence", []) if item.get("verified")]
    evidence_strength = min(1.0, len(verified) / 3)
    score = round(
        100
        * (
            term_fit * 0.35
            + industry_fit * 0.25
            + size_fit * 0.1
            + signal_fit * 0.15
            + evidence_strength * 0.15
        )
    )
    return {
        "score": score,
        "components": {
            "product evidence match": round(term_fit * 100),
            "industry fit": round(industry_fit * 100),
            "company size fit": round(size_fit * 100),
            "buying signal": round(signal_fit * 100),
            "verified evidence": round(evidence_strength * 100),
        },
        "matched_terms": matched_terms,
        "evidence_basis": " ".join(matched_terms) if matched_terms else "No product-specific terms matched saved evidence.",
    }
