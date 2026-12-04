"""
FastAPI web app for the lead generation tool.

Run with:  python app.py
           or: uvicorn app:app --reload
Then open: http://127.0.0.1:8000
"""

import csv
import hmac
import io
import json
import logging
import requests
import secrets
import sqlite3
from pathlib import Path
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, Form, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import auth
from auth import get_session_secret
from auth_routes import router as auth_router
from api_routes import router as api_router
from database import (
    count_leads,
    create_campaign,
    get_analytics,
    get_campaign,
    get_campaigns,
    get_company_relationships,
    get_connection,
    get_lead_activity,
    get_lead_outcome,
    get_lead_outcomes,
    get_lead_stats,
    get_leads_by_stage,
    get_leads_by_ids,
    init_db,
    mark_campaign_contacted,
    record_lead_outcome,
    refresh_company_relationships,
    get_recent_changes,
    update_lead_stage,
    update_campaign_spend,
    update_followup_status,
    update_campaign_draft,
    upsert_lead,
)
from graph import run_pipeline
from agents.dashboard_agent import ask_dashboard
from agents.monitoring import check_monitored_websites
from adaptive import train_adaptive_model
from campaigns import build_campaign_draft
from config import FRONTEND_ORIGINS, LEAD_SOURCE, SESSION_HTTPS_ONLY
from opportunity_engine import product_fit, research_completeness
from intelligence_service import refresh_market_intelligence
from database import (
    get_evaluation_metrics,
    get_knowledge_timeline,
    get_market_signals,
    get_opportunity_hypotheses,
    get_product_profile,
    get_score_history,
    save_product_profile,
    use_workspace_database,
    workspace_db_path,
)


def _template_context(request: Request) -> dict:
    csrf_token = request.session.setdefault("csrf_token", secrets.token_urlsafe(32))
    return {
        "csrf_token": csrf_token,
        "current_user": getattr(request.state, "user", None),
    }


async def _require_csrf(request: Request) -> None:
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    expected = request.session.get("csrf_token")
    submitted = request.headers.get("x-csrf-token")
    if not submitted:
        content_type = request.headers.get("content-type", "")
        if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
            form = await request.form()
            submitted = form.get("_csrf")
    if (
        not isinstance(expected, str)
        or not isinstance(submitted, str)
        or not hmac.compare_digest(expected, submitted)
    ):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")


app = FastAPI(
    title="Lead Generation Dashboard",
    dependencies=[Depends(_require_csrf)],
)
templates = Jinja2Templates(
    directory="templates",
    context_processors=[_template_context],
)
app.state.templates = templates
app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(auth_router)
app.include_router(api_router)

CRM_STAGES = ["New Lead", "Contacted", "Replied", "Meeting Scheduled", "Won", "Lost"]
PAGE_SIZE = 25
MAX_CSV_BYTES = 2_000_000
MAX_CSV_ROWS = 500
DEFAULT_INDUSTRY = "Programming Coaching"
DEFAULT_CITY = "Indore"
DEFAULT_CSV_PATH = "data/sample_leads.csv"
DEFAULT_RUN_LIMIT = 5

auth.init_auth_db()
init_db()  # ensures the unassigned legacy database is preserved and initialized


@app.middleware("http")
async def authenticate_and_select_workspace(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static/") or path in {
        "/login",
        "/register",
        "/forgot-password",
        "/reset-password",
        "/api/auth/csrf",
        "/api/auth/login",
        "/api/auth/register",
        "/api/auth/forgot-password",
        "/api/auth/reset-password",
    }:
        if "user_id" in request.session:
            user_id = request.session.get("user_id")
            session_version = request.session.get("session_version")
            if not isinstance(user_id, int) or not isinstance(session_version, int):
                request.session.clear()
            else:
                user = auth.get_user(user_id)
                if not user or user["session_version"] != session_version:
                    request.session.clear()
        return await call_next(request)

    user_id = request.session.get("user_id")
    session_version = request.session.get("session_version")
    if not isinstance(user_id, int) or not isinstance(session_version, int):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        destination = path
        if request.url.query:
            destination += "?" + request.url.query
        return RedirectResponse(
            "/login?" + urlencode({"next": destination}),
            status_code=303,
        )

    user = auth.get_user(user_id)
    if not user or user["session_version"] != session_version:
        request.session.clear()
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    request.state.user = user
    database_path = workspace_db_path(user_id)
    try:
        with use_workspace_database(database_path):
            if not Path(database_path).exists():
                init_db()
            return await call_next(request)
    except (OSError, sqlite3.Error):
        logging.getLogger(__name__).exception("Could not access a user workspace.")
        return HTMLResponse(
            "Your workspace could not be opened. Check the local database files and permissions.",
            status_code=503,
        )


app.add_middleware(
    SessionMiddleware,
    secret_key=get_session_secret(),
    session_cookie="leadscout_session",
    max_age=12 * 60 * 60,
    same_site="lax",
    https_only=SESSION_HTTPS_ONLY,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(FRONTEND_ORIGINS),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    stage: str = None,
    q: str = "",
    page: int = 1,
    notice: str = None,
    notice_type: str = "success",
    sort: str = "score_desc",
    qualification: str = None,
):
    """Searchable, paginated CRM dashboard."""
    search = q.strip()
    total = count_leads(stage=stage, search=search, qualification=qualification)
    page_count = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(page, 1), page_count)
    leads = get_leads_by_stage(
        stage=stage,
        search=search,
        limit=PAGE_SIZE,
        offset=(page - 1) * PAGE_SIZE,
        sort=sort,
        qualification=qualification,
    )
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "leads": leads,
            "stages": CRM_STAGES,
            "current_stage": stage,
            "q": q,
            "page": page,
            "page_count": page_count,
            "total": total,
            "stats": get_lead_stats(),
            "notice": notice,
            "notice_type": notice_type,
            "sort": sort,
            "qualification": qualification,
        },
    )


def _dashboard_notice(message: str, notice_type: str = "success"):
    query = urlencode({"notice": message, "notice_type": notice_type})
    return RedirectResponse(url=f"/?{query}", status_code=303)


@app.post("/leads/import")
async def import_leads(file: UploadFile = File(...)):
    """Import a CSV of leads directly into the CRM without running LLM agents."""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        return _dashboard_notice("Choose a CSV file to import.", "error")

    content = await file.read(MAX_CSV_BYTES + 1)
    await file.close()
    if len(content) > MAX_CSV_BYTES:
        return _dashboard_notice("CSV files must be 2 MB or smaller.", "error")

    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
        if not reader.fieldnames:
            return _dashboard_notice("The CSV is empty or has no header row.", "error")

        headers = {
            header.strip().lower(): header
            for header in reader.fieldnames
            if header and header.strip()
        }
        required = {"business_name", "industry", "city"}
        missing = sorted(required - headers.keys())
        if missing:
            return _dashboard_notice(
                f"CSV is missing required columns: {', '.join(missing)}.", "error"
            )

        records = []
        skipped = 0
        for row_number, row in enumerate(reader, start=2):
            if row_number > MAX_CSV_ROWS + 1:
                return _dashboard_notice(
                    f"Import up to {MAX_CSV_ROWS} CSV rows at a time.", "error"
                )
            values = {
                name: (row.get(source_name) or "").strip()
                for name, source_name in headers.items()
            }
            if not any(values.values()):
                continue
            if not all(values.get(field) for field in required):
                skipped += 1
                continue
            records.append(
                {
                    "business_name": values["business_name"],
                    "industry": values["industry"],
                    "city": values["city"],
                    "company_size": values.get("company_size") or None,
                    "address": values.get("address") or None,
                    "phone": values.get("phone") or None,
                    "email": values.get("email") or None,
                    "website": values.get("website") or None,
                }
            )
    except (UnicodeDecodeError, csv.Error):
        return _dashboard_notice(
            "Could not read the CSV. Save it as UTF-8 and retry.", "error"
        )

    if not records:
        return _dashboard_notice("No valid leads found in the CSV.", "error")

    for record in records:
        upsert_lead(record)

    message = f"Processed {len(records)} leads. Existing business and city matches were updated."
    if skipped:
        message += f" Skipped {skipped} rows missing a business name, industry, or city."
    return _dashboard_notice(message)


@app.get("/leads/export")
def export_leads(
    stage: str = None,
    q: str = "",
    sort: str = "score_desc",
    qualification: str = None,
):
    """Download the currently filtered CRM records as a spreadsheet-friendly CSV."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    fields = (
        "business_name",
        "industry",
        "city",
        "company_size",
        "address",
        "phone",
        "email",
        "website",
        "lead_score",
        "confidence",
        "qualification_status",
        "crm_stage",
    )
    writer.writerow(fields)
    for lead in get_leads_by_stage(
        stage=stage,
        search=q.strip(),
        sort=sort,
        qualification=qualification,
    ):
        row = []
        for field in fields:
            value = lead.get(field)
            text = "" if value is None else str(value)
            if text.startswith(("=", "+", "-", "@", "\t", "\r")):
                text = "'" + text
            row.append(text)
        writer.writerow(row)
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="leadscout-leads.csv"'},
    )


@app.post("/leads/{lead_id}/stage")
def change_lead_stage(lead_id: int, stage: str = Form(...)):
    if stage not in CRM_STAGES:
        query = urlencode({"notice": "Choose a valid CRM stage.", "notice_type": "error"})
        return RedirectResponse(url=f"/leads/{lead_id}?{query}", status_code=303)
    existing_outcome = get_lead_outcome(lead_id)
    if not update_lead_stage(lead_id, stage):
        return HTMLResponse("Lead not found", status_code=404)
    outcome = {"Won": "won", "Lost": "lost"}.get(stage, "open")
    if outcome != "open" or existing_outcome:
        record_lead_outcome(
            lead_id,
            outcome,
            existing_outcome.get("revenue", 0) if existing_outcome else 0,
            existing_outcome.get("notes", "") if existing_outcome else "",
        )
    query = urlencode({"notice": "CRM stage updated."})
    return RedirectResponse(url=f"/leads/{lead_id}?{query}", status_code=303)


@app.get("/leads/{lead_id}", response_class=HTMLResponse)
def lead_detail(request: Request, lead_id: int):
    """Full detail view for one lead: profile, audit, pain points, proposal, outreach."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = cur.fetchone()
    conn.close()

    if not row:
        return HTMLResponse("Lead not found", status_code=404)

    lead = dict(row)
    state = json.loads(lead["state_json"]) if lead.get("state_json") else {}

    return templates.TemplateResponse(
        request,
        "lead_detail.html",
        {
            "lead": lead,
            "state": state,
            "stages": CRM_STAGES,
            "activity": get_lead_activity(lead_id),
            "outcome": get_lead_outcome(lead_id),
            "completeness": research_completeness(state),
            "score_history": get_score_history(lead_id),
            "hypotheses": get_opportunity_hypotheses(lead_id),
            "notice": request.query_params.get("notice"),
            "notice_type": request.query_params.get("notice_type", "success"),
        },
    )


@app.get("/run", response_class=HTMLResponse)
def run_form(request: Request):
    """Form to trigger a new CSV-based pipeline run."""
    return templates.TemplateResponse(
        request,
        "run.html",
        {
            "result": None,
            "lead_source": LEAD_SOURCE,
            "industry": DEFAULT_INDUSTRY,
            "city": DEFAULT_CITY,
            "csv_path": DEFAULT_CSV_PATH,
            "limit": DEFAULT_RUN_LIMIT,
        },
    )


@app.post("/run", response_class=HTMLResponse)
def run_submit(
    request: Request,
    industry: str = Form(DEFAULT_INDUSTRY, min_length=1, max_length=120),
    city: str = Form(DEFAULT_CITY, min_length=1, max_length=120),
    csv_path: str = Form(DEFAULT_CSV_PATH),
    limit: int = Form(DEFAULT_RUN_LIMIT, ge=1, le=100),
):
    """
    Runs bounded batches synchronously; import larger lists directly into the CRM.
    """
    try:
        project_root = Path(__file__).resolve().parent
        csv_file = (project_root / csv_path).resolve()
        data_root = (project_root / "data").resolve()
        if csv_file.suffix.lower() != ".csv" or data_root not in csv_file.parents:
            raise ValueError("CSV path must point to a .csv file inside the project's data directory.")
        if not csv_file.is_file():
            raise FileNotFoundError(f"CSV file not found: {csv_path}")
        results = run_pipeline(
            industry=industry,
            city=city,
            csv_path=str(csv_file),
            limit=limit,
        )
    except (RuntimeError, requests.RequestException, OSError, csv.Error, ValueError) as error:
        message = (
            f"Lead source request failed ({type(error).__name__}). Check the API "
            "configuration, quota, and network connection."
            if isinstance(error, requests.RequestException)
            else str(error)
        )
        return templates.TemplateResponse(
            request,
            "run.html",
            {
                "result": None,
                "error": message,
                "lead_source": LEAD_SOURCE,
                "industry": industry,
                "city": city,
                "csv_path": csv_path,
                "limit": limit,
            },
            status_code=400,
        )
    summary = [
        {
            "name": r.get("business_name"),
            "score": r.get("lead_score", {}).get("score"),
            "errors": r.get("errors", []),
        }
        for r in results
    ]
    return templates.TemplateResponse(
        request,
        "run.html",
        {
            "result": summary,
            "lead_source": LEAD_SOURCE,
            "industry": industry,
            "city": city,
            "csv_path": csv_path,
            "limit": limit,
        },
    )


@app.get("/ask", response_class=HTMLResponse)
def ask_form(request: Request):
    return templates.TemplateResponse(request, "ask.html", {"answer": None, "question": None})


@app.post("/ask", response_class=HTMLResponse)
def ask_submit(request: Request, question: str = Form(..., min_length=3, max_length=500)):
    answer = ask_dashboard(question)
    return templates.TemplateResponse(
        request, "ask.html", {"answer": answer, "question": question}
    )


@app.get("/campaigns", response_class=HTMLResponse)
def campaigns_page(request: Request, notice: str = None, q: str = ""):
    search = q.strip()
    return templates.TemplateResponse(
        request,
        "campaigns.html",
        {
            "campaigns": get_campaigns(),
            "leads": get_leads_by_stage(search=search, limit=500),
            "lead_total": count_leads(search=search),
            "q": q,
            "notice": notice,
        },
    )


@app.post("/campaigns")
def campaign_create(
    name: str = Form(..., min_length=2, max_length=120),
    channel: str = Form(...),
    lead_ids: list[int] = Form([]),
):
    if channel not in {"email", "linkedin", "whatsapp"}:
        return RedirectResponse(
            "/campaigns?" + urlencode({"notice": "Choose a valid draft channel."}),
            status_code=303,
        )
    if not lead_ids or len(lead_ids) > 100:
        return RedirectResponse(
            "/campaigns?"
            + urlencode({"notice": "Select between 1 and 100 leads for a campaign."}),
            status_code=303,
        )
    leads = get_leads_by_ids(list(dict.fromkeys(lead_ids)))
    if len(leads) != len(set(lead_ids)):
        return RedirectResponse(
            "/campaigns?" + urlencode({"notice": "One or more selected leads no longer exist."}),
            status_code=303,
        )
    drafts = [dict(id=lead["id"], **build_campaign_draft(lead, channel)) for lead in leads]
    campaign_id = create_campaign(name.strip(), channel, drafts)
    return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)


@app.get("/campaigns/{campaign_id}", response_class=HTMLResponse)
def campaign_detail(request: Request, campaign_id: int, notice: str = None):
    campaign = get_campaign(campaign_id)
    if not campaign:
        return HTMLResponse("Campaign not found", status_code=404)
    return templates.TemplateResponse(
        request, "campaign_detail.html", {"campaign": campaign, "notice": notice}
    )


@app.post("/campaigns/{campaign_id}/drafts/{lead_id}")
def campaign_update_draft(
    campaign_id: int,
    lead_id: int,
    subject: str = Form(""),
    message: str = Form(..., min_length=10, max_length=10000),
    status: str = Form("draft"),
):
    if status not in {"draft", "approved", "rejected"}:
        return HTMLResponse("Invalid outreach draft status.", status_code=400)
    effective_status = update_campaign_draft(
        campaign_id,
        lead_id,
        subject.strip() or None,
        message,
        status,
    )
    if effective_status is None:
        return HTMLResponse("Campaign draft not found", status_code=404)
    if effective_status != status:
        notice = "Draft edits saved as pending review; approve the unchanged draft to continue."
    else:
        notice = f"Draft saved and {effective_status}."
    return RedirectResponse(
        f"/campaigns/{campaign_id}?" + urlencode({"notice": notice}),
        status_code=303,
    )


@app.post("/campaigns/{campaign_id}/contacts/{lead_id}")
def campaign_mark_contacted(campaign_id: int, lead_id: int):
    if not mark_campaign_contacted(campaign_id, lead_id):
        return HTMLResponse("Campaign contact not found", status_code=404)
    return RedirectResponse(f"/campaigns/{campaign_id}?notice=Contact+logged", status_code=303)


@app.post("/campaigns/{campaign_id}/follow-ups/{lead_id}/{step_index}")
def campaign_followup_update(
    campaign_id: int,
    lead_id: int,
    step_index: int,
    status: str = Form(...),
):
    if status not in {"sent", "skipped", "draft"}:
        return HTMLResponse("Invalid follow-up status", status_code=400)
    if not update_followup_status(campaign_id, lead_id, step_index, status):
        return HTMLResponse("Follow-up not found", status_code=404)
    return RedirectResponse(f"/campaigns/{campaign_id}?notice=Follow-up+updated", status_code=303)


@app.post("/campaigns/{campaign_id}/spend")
def campaign_record_spend(campaign_id: int, spend: float = Form(..., ge=0)):
    if not update_campaign_spend(campaign_id, spend):
        return HTMLResponse("Campaign not found", status_code=404)
    return RedirectResponse(f"/campaigns/{campaign_id}?notice=Spend+saved", status_code=303)


@app.get("/analytics", response_class=HTMLResponse)
def analytics_page(request: Request, notice: str = None, q: str = ""):
    search = q.strip()
    return templates.TemplateResponse(
        request,
        "analytics.html",
        {
            "analytics": get_analytics(),
            "leads": get_leads_by_stage(search=search, limit=500),
            "lead_total": count_leads(search=search),
            "outcomes": get_lead_outcomes(),
            "q": q,
            "notice": notice,
        },
    )


@app.post("/analytics/leads/{lead_id}")
def analytics_record_outcome(
    lead_id: int,
    outcome: str = Form(...),
    revenue: float = Form(0, ge=0),
    notes: str = Form("", max_length=1000),
):
    if outcome not in {"won", "lost", "open"}:
        return HTMLResponse("Choose won, lost, or open.", status_code=400)
    if not record_lead_outcome(lead_id, outcome, revenue, notes.strip()):
        return HTMLResponse("Lead not found", status_code=404)
    if outcome in {"won", "lost"}:
        update_lead_stage(lead_id, {"won": "Won", "lost": "Lost"}[outcome])
    return RedirectResponse("/analytics?notice=Outcome+saved", status_code=303)


@app.post("/analytics/adaptive/train")
def analytics_train_adaptive():
    result = train_adaptive_model()
    message = result.get("message", result.get("status", "Training complete"))
    return RedirectResponse("/analytics?" + urlencode({"notice": message}), status_code=303)


@app.get("/monitoring", response_class=HTMLResponse)
def monitoring_page(request: Request, notice: str = None, result: str = None):
    return templates.TemplateResponse(
        request,
        "monitoring.html",
        {"changes": get_recent_changes(), "notice": notice, "result": result},
    )


@app.post("/monitoring/check", response_class=HTMLResponse)
def monitoring_check(request: Request):
    result = check_monitored_websites()
    summary = (
        f"Checked {result['checked']} websites; detected {len(result['changed'])} changes; "
        f"skipped {result['skipped']} leads without a website; encountered {len(result['errors'])} errors."
    )
    return templates.TemplateResponse(
        request,
        "monitoring.html",
        {
            "changes": get_recent_changes(),
            "notice": summary,
            "result": result,
        },
    )


@app.get("/network", response_class=HTMLResponse)
def network_page(request: Request, notice: str = None):
    return templates.TemplateResponse(
        request,
        "network.html",
        {"relations": get_company_relationships(), "notice": notice},
    )


@app.post("/network/refresh")
def network_refresh():
    relations = refresh_company_relationships()
    return RedirectResponse(
        "/network?" + urlencode({"notice": f"Rebuilt {len(relations)} evidence-based relationships."}),
        status_code=303,
    )


def _split_profile_values(value: str) -> list[str]:
    return list(
        dict.fromkeys(
            item.strip()
            for item in value.replace("\n", ",").split(",")
            if item.strip()
        )
    )


@app.get("/signals", response_class=HTMLResponse)
def signals_page(request: Request, notice: str = None):
    return templates.TemplateResponse(
        request,
        "signals.html",
        {
            "signals": get_market_signals(),
            "notice": notice,
        },
    )


@app.post("/signals/refresh")
def signals_refresh():
    result = refresh_market_intelligence()
    message = (
        f"Reviewed {result['leads_reviewed']} leads, found "
        f"{result['signals_found']} evidence-backed signal matches, and saved "
        f"{result['new_signals']} new events."
    )
    if not result["signals_found"]:
        message += " No signals were inferred because saved website text had no matching evidence."
    return RedirectResponse(
        "/signals?" + urlencode({"notice": message}), status_code=303
    )


@app.get("/opportunities", response_class=HTMLResponse)
def opportunities_page(request: Request, notice: str = None):
    profile = get_product_profile()
    leads = get_leads_by_stage(limit=1000)
    ranked = []
    if profile:
        for lead in leads:
            ranked.append({**lead, "fit": product_fit(lead, profile)})
        ranked.sort(key=lambda item: item["fit"]["score"], reverse=True)
    return templates.TemplateResponse(
        request,
        "opportunities.html",
        {
            "profile": profile,
            "ranked_leads": ranked,
            "hypotheses": get_opportunity_hypotheses(limit=100),
            "notice": notice,
        },
    )


@app.post("/opportunities/profile")
def opportunities_save_profile(
    name: str = Form(..., min_length=2, max_length=120),
    description: str = Form(..., min_length=10, max_length=3000),
    capabilities: str = Form(""),
    target_industries: str = Form(""),
    target_sizes: str = Form(""),
    problems_solved: str = Form(""),
    technologies: str = Form(""),
):
    profile = {
        "name": name.strip(),
        "description": description.strip(),
        "capabilities": _split_profile_values(capabilities)[:30],
        "target_industries": _split_profile_values(target_industries)[:30],
        "target_sizes": _split_profile_values(target_sizes)[:10],
        "problems_solved": _split_profile_values(problems_solved)[:30],
        "technologies": _split_profile_values(technologies)[:30],
    }
    save_product_profile(profile)
    refresh_market_intelligence()
    return RedirectResponse(
        "/opportunities?" + urlencode({"notice": "Product profile saved; opportunity matches refreshed."}),
        status_code=303,
    )


@app.get("/research", response_class=HTMLResponse)
def research_page(request: Request):
    leads = get_leads_by_stage(limit=1000)
    research_rows = []
    for lead in leads:
        state = json.loads(lead["state_json"] or "{}")
        research_rows.append(
            {**lead, "completeness": research_completeness(state)}
        )
    research_rows.sort(key=lambda row: row["completeness"]["percent"])
    return templates.TemplateResponse(
        request,
        "research.html",
        {"leads": research_rows, "timeline": get_knowledge_timeline()},
    )


@app.get("/evaluation", response_class=HTMLResponse)
def evaluation_page(request: Request):
    return templates.TemplateResponse(
        request,
        "evaluation.html",
        {
            "metrics": get_evaluation_metrics(),
            "analytics": get_analytics(),
        },
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
        timeout_graceful_shutdown=5,
    )