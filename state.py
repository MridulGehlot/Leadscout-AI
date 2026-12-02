"""
Shared state object passed between every agent node in the LangGraph pipeline.

Design principle: each agent only WRITES to its own section of state and READS
whatever upstream sections it needs. Nothing is deleted along the way, so by
the time a lead reaches the Dashboard Agent, the full research trail is intact
and auditable (useful for your portfolio demo: you can show the "why" behind
every score).
"""

from typing import TypedDict, List, Optional, Literal


class BusinessProfile(TypedDict, total=False):
    services: List[str]
    num_branches: Optional[int]
    google_rating: Optional[float]
    google_review_count: Optional[int]
    social_profiles: dict  # e.g. {"instagram": url, "facebook": url}
    tech_stack: List[str]  # e.g. ["WordPress", "WooCommerce"]
    has_booking_system: bool
    contact_methods: List[str]  # e.g. ["phone", "whatsapp", "form"]
    decision_makers: List["PublicDecisionMakerState"]


class PublicDecisionMakerState(TypedDict):
    name: str
    role: str
    evidence: str
    source: str


class WebsiteAudit(TypedDict, total=False):
    has_website: bool
    url: Optional[str]
    has_ssl: bool
    mobile_friendly: Optional[bool]
    seo_issues: List[str]
    performance_notes: List[str]
    accessibility_notes: List[str]
    trust_signals_present: List[str]
    trust_signals_missing: List[str]
    conversion_opportunities: List[str]


class CompetitorInsight(TypedDict, total=False):
    competitor_name: str
    competitor_url: Optional[str]
    advantages_over_lead: List[str]  # things the competitor does that the lead doesn't


class PainPoint(TypedDict, total=False):
    issue: str
    evidence: str  # what data point led to this conclusion
    severity: Literal["low", "medium", "high"]


class Opportunity(TypedDict, total=False):
    action: str  # e.g. "Add online booking"
    rationale: str  # business reasoning, not a guaranteed metric
    estimated_impact: Literal["low", "medium", "high"]


class LeadScore(TypedDict, total=False):
    score: int  # 0-100
    reasons: List[str]
    raw_score: int
    confidence: float
    confidence_factors: List[str]
    adaptive_score: Optional[int]
    category: Literal["Hot", "Warm", "Cold"]
    factor_breakdown: dict


class Evidence(TypedDict, total=False):
    claim: str
    source: str
    source_type: str
    snippet: str
    observed_at: str
    verified: bool
    confidence: float


class BuyingSignal(TypedDict, total=False):
    signal: str
    category: str
    evidence: str
    source: str
    confidence: float


class Qualification(TypedDict, total=False):
    status: Literal["qualified", "review", "disqualified"]
    reasons: List[str]


class Proposal(TypedDict, total=False):
    recommended_services: List[str]
    summary: str


class OutreachDraft(TypedDict, total=False):
    email: Optional[str]
    linkedin_message: Optional[str]
    whatsapp_message: Optional[str]


CRMStage = Literal[
    "New Lead", "Contacted", "Replied", "Meeting Scheduled", "Won", "Lost"
]


class LeadState(TypedDict, total=False):
    # --- Agent 1: Lead Discovery ---
    business_name: str
    industry: str
    city: str
    company_size: Optional[str]
    address: Optional[str]
    phone: Optional[str]
    website: Optional[str]
    place_id: Optional[str]  # Google Places reference, if used
    source: Optional[str]
    source_reference: Optional[str]
    place_evidence: List[Evidence]
    business_status: Optional[str]
    source_confidence: float

    # --- Agent 2: Business Research ---
    profile: BusinessProfile
    site_observations: dict
    evidence: List[Evidence]
    buying_signals: List[BuyingSignal]
    research_gaps: List[str]
    qualification: Qualification
    company_facts: dict

    # --- Agent 3: Website Audit ---
    audit: WebsiteAudit

    # --- Agent 4: Competitor Analysis ---
    competitors: List[CompetitorInsight]

    # --- Agent 5: Pain Point Detection ---
    pain_points: List[PainPoint]

    # --- Agent 6: Opportunity Estimation ---
    opportunities: List[Opportunity]

    # --- Agent 7: Lead Scoring ---
    lead_score: LeadScore

    # --- Agent 8: Proposal Generation ---
    proposal: Proposal

    # --- Agent 9: Outreach ---
    outreach: OutreachDraft

    # --- Agent 10/11: CRM + Follow-up ---
    crm_stage: CRMStage
    crm_id: Optional[int]
    last_contacted_at: Optional[str]
    follow_up_draft: Optional[str]
    memory: List[dict]
    change_history: List[dict]

    # --- pipeline bookkeeping ---
    errors: List[str]  # non-fatal issues collected along the way, e.g. "no website found"