from __future__ import annotations

import json
import secrets
import csv
import io
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import Response
from pydantic import BaseModel, Field

import auth
from adaptive import train_adaptive_model
from agents.dashboard_agent import ask_dashboard
from agents.monitoring import check_monitored_websites
from campaigns import build_campaign_draft
from config import LEAD_SOURCE
from database import (
    count_leads,
    create_campaign,
    get_analytics,
    get_campaign,
    get_campaigns,
    get_company_relationships,
    get_evaluation_metrics,
    get_knowledge_timeline,
    get_lead_activity,
    get_lead_outcome,
    get_lead_outcomes,
    get_lead_stats,
    get_leads_by_ids,
    get_leads_by_stage,
    get_market_signals,
    get_opportunity_hypotheses,
    get_product_profile,
    get_recent_changes,
    get_score_history,
    init_db,
    mark_campaign_contacted,
    record_lead_outcome,
    refresh_company_relationships,
    save_product_profile,
    update_campaign_draft,
    update_campaign_spend,
    update_followup_status,
    update_lead_stage,
    upsert_lead,
    use_workspace_database,
    workspace_db_path,
)
from graph import run_pipeline
from intelligence_service import refresh_market_intelligence
from opportunity_engine import product_fit, research_completeness

router = APIRouter(prefix="/api")
CRM_STAGES = ["New Lead", "Contacted", "Replied", "Meeting Scheduled", "Won", "Lost"]


class LoginPayload(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=128)


class RegisterPayload(BaseModel):
    email: str
    password: str = Field(min_length=12, max_length=128)
    password_confirmation: str = Field(min_length=12, max_length=128)


class ForgotPasswordPayload(BaseModel):
    email: str


class ResetPasswordPayload(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=12, max_length=128)
    password_confirmation: str = Field(min_length=12, max_length=128)


class CampaignCreatePayload(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    channel: str
    lead_ids: list[int] = Field(min_length=1, max_length=100)


class CampaignDraftPayload(BaseModel):
    subject: str | None = Field(default=None, max_length=240)
    message: str = Field(min_length=10, max_length=10000)
    status: str = "draft"


def _start_session(request: Request, user: dict) -> None:
    request.session.clear()
    request.session["user_id"] = user["id"]
    request.session["session_version"] = user["session_version"]
    request.session["csrf_token"] = secrets.token_urlsafe(32)


def _prepare_workspace(user_id: int) -> None:
    path = workspace_db_path(user_id)
    with use_workspace_database(path):
        init_db()


def _current_user(request: Request) -> dict:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def _lead_json(lead: dict) -> dict:
    item = dict(lead)
    state = json.loads(item.get("state_json") or "{}")
    signals = state.get("buying_signals") or []
    item["buying_signal"] = signals[0].get("signal") if signals else None
    item["research_status"] = "Researched" if item.get("lead_score") is not None else "Pending"
    return item


@router.get("/auth/csrf")
def auth_csrf(request: Request):
    token = request.session.setdefault("csrf_token", secrets.token_urlsafe(32))
    return {"csrf_token": token}


@router.get("/auth/me")
def auth_me(request: Request):
    user = _current_user(request)
    return {"id": user["id"], "email": user["email"]}


@router.post("/auth/login")
def api_login(payload: LoginPayload, request: Request):
    user = auth.authenticate_user(payload.email, payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="Email or password is incorrect")
    _prepare_workspace(user["id"])
    _start_session(request, user)
    return {"user": {"id": user["id"], "email": user["email"]}, "csrf_token": request.session["csrf_token"]}


@router.post("/auth/register")
def api_register(payload: RegisterPayload, request: Request):
    normalized_email = payload.email.strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized_email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    if payload.password != payload.password_confirmation:
        raise HTTPException(status_code=400, detail="The passwords do not match")
    user = auth.create_user(normalized_email, payload.password)
    if not user:
        raise HTTPException(status_code=409, detail="An account with that email already exists")
    try:
        _prepare_workspace(user["id"])
    except Exception:
        auth.delete_user(user["id"])
        raise
    _start_session(request, user)
    return {"user": {"id": user["id"], "email": user["email"]}, "csrf_token": request.session["csrf_token"]}


@router.post("/auth/logout")
def api_logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.post("/auth/forgot-password")
def api_forgot(payload: ForgotPasswordPayload):
    configuration_error = auth.smtp_configuration_error()
    if configuration_error:
        raise HTTPException(status_code=503, detail=configuration_error)
    token = auth.create_password_reset_token(payload.email)
    if token:
        auth.send_password_reset_email(payload.email, token)
    return {"message": "If that account exists, a password-reset link has been sent."}


@router.post("/auth/reset-password")
def api_reset(payload: ResetPasswordPayload):
    if payload.password != payload.password_confirmation:
        raise HTTPException(status_code=400, detail="The passwords do not match")
    if not auth.reset_password(payload.token, payload.password):
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired")
    return {"ok": True}


@router.get("/dashboard")
def dashboard_api(request: Request, stage: str | None = None, q: str = "", page: int = 1,
                   sort: str = "score_desc", qualification: str | None = None):
    _current_user(request)
    search = q.strip()
    page_size = 25
    total = count_leads(stage=stage, search=search, qualification=qualification)
    page_count = max(1, (total + page_size - 1) // page_size)
    page = min(max(page, 1), page_count)
    leads = get_leads_by_stage(stage=stage, search=search, limit=page_size,
                               offset=(page - 1) * page_size, sort=sort,
                               qualification=qualification)
    return {
        "leads": [_lead_json(row) for row in leads],
        "stats": get_lead_stats(),
        "stages": CRM_STAGES,
        "page": page,
        "page_count": page_count,
        "total": total,
        "filters": {"stage": stage, "q": q, "sort": sort, "qualification": qualification},
    }


@router.get("/leads/{lead_id:int}")
def lead_detail_api(request: Request, lead_id: int):
    _current_user(request)
    rows = get_leads_by_ids([lead_id])
    if not rows:
        raise HTTPException(status_code=404, detail="Lead not found")
    lead = _lead_json(rows[0])
    state = json.loads(lead.get("state_json") or "{}")
    return {
        "lead": lead,
        "state": state,
        "activity": get_lead_activity(lead_id),
        "outcome": get_lead_outcome(lead_id),
        "completeness": research_completeness(state),
        "score_history": get_score_history(lead_id),
        "hypotheses": get_opportunity_hypotheses(lead_id=lead_id),
        "stages": CRM_STAGES,
    }


@router.patch("/leads/{lead_id}/stage")
def update_stage_api(request: Request, lead_id: int, stage: str):
    _current_user(request)
    if stage not in CRM_STAGES:
        raise HTTPException(status_code=400, detail="Invalid CRM stage")
    if not update_lead_stage(lead_id, stage):
        raise HTTPException(status_code=404, detail="Lead not found")
    existing = get_lead_outcome(lead_id)
    outcome = {"Won": "won", "Lost": "lost"}.get(stage)
    if outcome:
        record_lead_outcome(lead_id, outcome, existing.get("revenue", 0) if existing else 0,
                            existing.get("notes", "") if existing else "")
    return {"ok": True, "stage": stage}


@router.post("/leads/import")
async def import_leads_api(request: Request, file: UploadFile = File(...)):
    _current_user(request)
    content = await file.read(2_000_001)
    if len(content) > 2_000_000:
        raise HTTPException(status_code=400, detail="CSV files must be 2 MB or smaller")
    try:
        text = content.decode("utf-8-sig")
        import csv
        import io
        reader = csv.DictReader(io.StringIO(text))
        headers = {h.strip().lower(): h for h in (reader.fieldnames or []) if h}
        required = {"business_name", "industry", "city"}
        missing = sorted(required - headers.keys())
        if missing:
            raise HTTPException(status_code=400, detail=f"Missing columns: {', '.join(missing)}")
        processed = 0
        for index, row in enumerate(reader):
            if index >= 500:
                raise HTTPException(status_code=400, detail="Imports support up to 500 rows")
            values = {name: (row.get(source_name) or "").strip()
                      for name, source_name in headers.items()}
            if not all(values.get(field) for field in required):
                continue
            upsert_lead({field: values.get(field) for field in ("business_name", "industry", "city", "company_size", "address", "phone", "email", "website")})
            processed += 1
        if not processed:
            raise HTTPException(status_code=400, detail="No valid CSV leads found")
        return {"processed": processed}
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded")


@router.get("/leads/export")
def export_leads_api(request: Request, stage: str | None = None, q: str = "",
                     sort: str = "score_desc", qualification: str | None = None):
    _current_user(request)
    fields = (
        "business_name", "industry", "city", "company_size", "address", "phone",
        "email", "website", "lead_score", "confidence", "qualification_status", "crm_stage",
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(fields)
    for lead in get_leads_by_stage(stage=stage, search=q.strip(), sort=sort,
                                   qualification=qualification, limit=10000):
        values = []
        for field in fields:
            value = lead.get(field)
            text = "" if value is None else str(value)
            if text.startswith(("=", "+", "-", "@", "\t", "\r")):
                text = "'" + text
            values.append(text)
        writer.writerow(values)
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="leadscout-leads.csv"'},
    )


@router.get("/pipeline")
def pipeline_info(request: Request):
    _current_user(request)
    return {
        "source": LEAD_SOURCE,
        "default_csv_path": "data/sample_leads.csv",
        "stages": [
            "Business Research", "Website Audit", "Lead Intelligence", "Competitor Analysis",
            "Pain Point Detection", "Opportunity Estimation", "Lead Scoring",
            "Proposal Generation", "Outreach Draft", "CRM Update",
        ],
    }


@router.post("/pipeline/run")
def pipeline_run(request: Request, industry: str, city: str, limit: int = 5, csv_path: str = "data/sample_leads.csv"):
    _current_user(request)
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="Limit must be between 1 and 100")
    project_root = Path(__file__).resolve().parent
    csv_file = (project_root / csv_path).resolve()
    data_root = (project_root / "data").resolve()
    if LEAD_SOURCE == "csv" and (
        csv_file.suffix.lower() != ".csv" or data_root not in csv_file.parents
    ):
        raise HTTPException(
            status_code=400,
            detail="CSV path must point to a .csv file inside the project's data directory",
        )
    if LEAD_SOURCE == "csv" and not csv_file.is_file():
        raise HTTPException(status_code=404, detail="CSV file was not found")
    results = run_pipeline(
        industry=industry,
        city=city,
        csv_path=str(csv_file) if LEAD_SOURCE == "csv" else None,
        limit=limit,
    )
    return {"results": [{"name": r.get("business_name"), "score": r.get("lead_score", {}).get("score"), "errors": r.get("errors", [])} for r in results]}


@router.post("/ask")
def ask_api(request: Request, question: str):
    _current_user(request)
    if len(question.strip()) < 3:
        raise HTTPException(status_code=400, detail="Question is too short")
    return {"question": question, "answer": ask_dashboard(question)}


@router.get("/campaigns")
def campaigns_api(request: Request, q: str = ""):
    _current_user(request)
    return {"campaigns": get_campaigns(), "leads": [_lead_json(row) for row in get_leads_by_stage(search=q.strip(), limit=500)], "lead_total": count_leads(search=q.strip())}


@router.post("/campaigns")
def campaign_create_api(payload: CampaignCreatePayload, request: Request):
    _current_user(request)
    if payload.channel not in {"email", "linkedin", "whatsapp"}:
        raise HTTPException(status_code=400, detail="Invalid channel")
    if not payload.lead_ids or len(payload.lead_ids) > 100:
        raise HTTPException(status_code=400, detail="Select between 1 and 100 leads")
    unique_ids = list(dict.fromkeys(payload.lead_ids))
    leads = get_leads_by_ids(unique_ids)
    if len(leads) != len(set(unique_ids)):
        raise HTTPException(status_code=400, detail="One or more selected leads no longer exist")
    drafts = [dict(id=lead["id"], **build_campaign_draft(lead, payload.channel)) for lead in leads]
    campaign_id = create_campaign(payload.name.strip(), payload.channel, drafts)
    return {"id": campaign_id}


@router.get("/campaigns/{campaign_id}")
def campaign_detail_api(request: Request, campaign_id: int):
    _current_user(request)
    campaign = get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"campaign": campaign}


@router.put("/campaigns/{campaign_id}/drafts/{lead_id}")
def campaign_draft_api(request: Request, campaign_id: int, lead_id: int,
                        payload: CampaignDraftPayload):
    _current_user(request)
    if payload.status not in {"draft", "approved", "rejected"}:
        raise HTTPException(status_code=400, detail="Invalid draft status")
    effective = update_campaign_draft(
        campaign_id, lead_id, payload.subject, payload.message, payload.status
    )
    if effective is None:
        raise HTTPException(status_code=404, detail="Campaign draft not found")
    return {"status": effective}


@router.post("/campaigns/{campaign_id}/contacts/{lead_id}")
def campaign_contact_api(request: Request, campaign_id: int, lead_id: int):
    _current_user(request)
    if not mark_campaign_contacted(campaign_id, lead_id):
        raise HTTPException(status_code=404, detail="Campaign contact not found")
    return {"ok": True}


@router.post("/campaigns/{campaign_id}/follow-ups/{lead_id}/{step_index}")
def campaign_followup_api(request: Request, campaign_id: int, lead_id: int, step_index: int, status: str):
    _current_user(request)
    if status not in {"sent", "skipped", "draft"}:
        raise HTTPException(status_code=400, detail="Invalid follow-up status")
    if not update_followup_status(campaign_id, lead_id, step_index, status):
        raise HTTPException(status_code=404, detail="Follow-up not found")
    return {"ok": True}


@router.patch("/campaigns/{campaign_id}/spend")
def campaign_spend_api(request: Request, campaign_id: int, spend: float):
    _current_user(request)
    if not update_campaign_spend(campaign_id, spend):
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"ok": True, "spend": spend}


@router.get("/analytics")
def analytics_api(request: Request):
    _current_user(request)
    return {"analytics": get_analytics(), "outcomes": get_lead_outcomes(), "leads": [_lead_json(row) for row in get_leads_by_stage(limit=500)]}


@router.post("/analytics/leads/{lead_id}")
def analytics_outcome_api(request: Request, lead_id: int, outcome: str, revenue: float = 0, notes: str = ""):
    _current_user(request)
    if outcome not in {"won", "lost", "open"}:
        raise HTTPException(status_code=400, detail="Invalid outcome")
    if not record_lead_outcome(lead_id, outcome, revenue, notes):
        raise HTTPException(status_code=404, detail="Lead not found")
    if outcome != "open":
        update_lead_stage(lead_id, "Won" if outcome == "won" else "Lost")
    return {"ok": True}


@router.post("/analytics/adaptive/train")
def adaptive_train_api(request: Request):
    _current_user(request)
    return train_adaptive_model()


@router.get("/monitoring")
def monitoring_api(request: Request):
    _current_user(request)
    return {"changes": get_recent_changes()}


@router.post("/monitoring/check")
def monitoring_check_api(request: Request):
    _current_user(request)
    return check_monitored_websites()


@router.get("/network")
def network_api(request: Request):
    _current_user(request)
    return {"relations": get_company_relationships()}


@router.post("/network/refresh")
def network_refresh_api(request: Request):
    _current_user(request)
    relations = refresh_company_relationships()
    return {"relations": relations}


@router.get("/signals")
def signals_api(request: Request):
    _current_user(request)
    return {"signals": get_market_signals()}


@router.post("/signals/refresh")
def signals_refresh_api(request: Request):
    _current_user(request)
    return refresh_market_intelligence()


@router.get("/opportunities")
def opportunities_api(request: Request):
    _current_user(request)
    profile = get_product_profile()
    leads = get_leads_by_stage(limit=1000)
    ranked = []
    if profile:
        ranked = [{**lead, "fit": product_fit(lead, profile)} for lead in leads]
        ranked.sort(key=lambda item: item["fit"]["score"], reverse=True)
    return {"profile": profile, "ranked_leads": ranked, "hypotheses": get_opportunity_hypotheses(limit=100)}


class ProductProfilePayload(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=10, max_length=3000)
    capabilities: list[str] = Field(default_factory=list)
    target_industries: list[str] = Field(default_factory=list)
    target_sizes: list[str] = Field(default_factory=list)
    problems_solved: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)


@router.post("/opportunities/profile")
def opportunities_profile_api(request: Request, payload: ProductProfilePayload):
    _current_user(request)
    profile = payload.model_dump()
    save_product_profile(profile)
    refresh_market_intelligence()
    return {"profile": profile}


@router.get("/research")
def research_api(request: Request):
    _current_user(request)
    rows = []
    for lead in get_leads_by_stage(limit=1000):
        state = json.loads(lead["state_json"] or "{}")
        rows.append({**lead, "completeness": research_completeness(state)})
    rows.sort(key=lambda row: row["completeness"]["percent"])
    return {"leads": rows, "timeline": get_knowledge_timeline()}


@router.get("/evaluation")
def evaluation_api(request: Request):
    _current_user(request)
    return {"metrics": get_evaluation_metrics(), "analytics": get_analytics()}
