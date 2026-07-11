"""
FastAPI web app for the lead generation tool.

Run with:  uvicorn app:app --reload
Then open: http://127.0.0.1:8000
"""

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
import json

from database import get_leads_by_stage, get_connection, init_db
from graph import run_pipeline
from agents.dashboard_agent import ask_dashboard

app = FastAPI(title="Lead Generation Dashboard")
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

init_db()  # ensures leads table exists on startup


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, stage: str = None):
    """Leads table, optionally filtered by CRM stage."""
    leads = get_leads_by_stage(stage)
    stages = ["New Lead", "Contacted", "Replied", "Meeting Scheduled", "Won", "Lost"]
    return templates.TemplateResponse(
        request,
        "index.html",
        {"leads": leads, "stages": stages, "current_stage": stage},
    )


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
        {"lead": lead, "state": state},
    )


@app.get("/run", response_class=HTMLResponse)
def run_form(request: Request):
    """Form to trigger a new CSV-based pipeline run."""
    return templates.TemplateResponse(request, "run.html", {"result": None})


@app.post("/run", response_class=HTMLResponse)
def run_submit(
    request: Request,
    industry: str = Form(...),
    city: str = Form(...),
    csv_path: str = Form("data/sample_leads.csv"),
    limit: int = Form(5),
):
    """
    Runs the pipeline synchronously. Fine for a demo/small batch; for larger
    batches you'd want a background task (e.g. FastAPI BackgroundTasks or
    a proper task queue) so the request doesn't block/time out.
    """
    results = run_pipeline(industry=industry, city=city, csv_path=csv_path, limit=limit)
    summary = [
        {
            "name": r.get("business_name"),
            "score": r.get("lead_score", {}).get("score"),
            "errors": r.get("errors", []),
        }
        for r in results
    ]
    return templates.TemplateResponse(request, "run.html", {"result": summary})


@app.get("/ask", response_class=HTMLResponse)
def ask_form(request: Request):
    return templates.TemplateResponse(request, "ask.html", {"answer": None, "question": None})


@app.post("/ask", response_class=HTMLResponse)
def ask_submit(request: Request, question: str = Form(...)):
    answer = ask_dashboard(question)
    return templates.TemplateResponse(
        request, "ask.html", {"answer": answer, "question": question}
    )