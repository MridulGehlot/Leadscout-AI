"""
Agent 7: Lead Scoring

Aggregates every signal collected so far (profile, audit, competitors, pain
points, opportunities) into a single 0-100 score with reasons. This score is
what the CRM and Dashboard Agent sort/filter on, so the reasons matter as
much as the number - they're what a salesperson reads before calling.
"""

from agents.intelligence import confidence_for_lead
from state import LeadState, LeadScore


def score_category(score: int) -> str:
    if score >= 75:
        return "Hot"
    if score >= 50:
        return "Warm"
    return "Cold"


# --- Agent entry point ---
def run_lead_scoring(lead: LeadState) -> LeadState:
    confidence, factors = confidence_for_lead(lead)
    qualification = lead.get("qualification", {})
    if qualification.get("status") == "disqualified":
        raw_score = 0
        score = 0
        reasons = qualification.get("reasons", ["Lead did not meet qualification criteria"])
    else:
        signals = lead.get("buying_signals", [])
        pain_points = lead.get("pain_points", [])
        opportunities = lead.get("opportunities", [])
        profile = lead.get("profile", {})
        audit = lead.get("audit", {})
        evidence_count = sum(
            1 for item in lead.get("evidence", []) if item.get("verified")
        )
        company_facts = lead.get("company_facts", {})
        breakdown = {
            "Evidence quality (25)": min(25, round(evidence_count * (25 / 3))),
            "Buying signals (25)": min(25, len(signals) * 8),
            "Need and opportunity fit (20)": min(
                20, len(pain_points) * 4 + len(opportunities) * 2
            ),
            "Business readiness (15)": (
                (5 if audit.get("has_website") or lead.get("website") else 0)
                + (5 if profile.get("services") else 0)
                + (
                    5
                    if profile.get("num_branches")
                    or profile.get("google_rating")
                    or profile.get("tech_stack")
                    or company_facts
                    else 0
                )
            ),
            "Contact availability (15)": (
                15 if lead.get("phone") or lead.get("email") else 0
            ),
        }
        raw_score = sum(breakdown.values())
        score = raw_score
        reasons = [
            f"{name}: {points} points"
            for name, points in breakdown.items()
            if points > 0
        ]
        if not reasons:
            reasons = ["Missing evidence; lead requires additional research."]

    category = score_category(score)
    if qualification.get("status") == "disqualified":
        breakdown = {"Qualification": 0}

    lead["lead_score"] = LeadScore(
        score=score,
        raw_score=raw_score,
        confidence=confidence,
        confidence_factors=factors,
        reasons=reasons,
        category=category,
        factor_breakdown=breakdown,
    )
    return lead