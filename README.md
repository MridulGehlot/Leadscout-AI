# AI Lead Generation Tool

A multi-agent lead generation pipeline built with **LangChain** and **LangGraph**. Discovers local businesses, researches them, audits their websites, analyzes competitors, detects pain points, scores leads, and generates personalized outreach — all orchestrated as a LangGraph `StateGraph`, with a FastAPI web dashboard on top.

## Architecture

12 agents, 9 of which run as a LangGraph pipeline per lead:

```
Lead Discovery (entry point, produces a list of leads)
        ↓
Business Research → Website Audit → Competitor Analysis
        ↓
Pain Point Detection → Opportunity Estimation → Lead Scoring
        ↓
Proposal Generation → Outreach → CRM Update
```

Follow-up and Dashboard agents run independently, outside the main graph.

Every agent that returns structured data uses the same LangChain pattern: a **Pydantic model** for the output shape, a **`ChatPromptTemplate`** for instructions, and **`with_structured_output()`** composed via **LCEL** (`prompt | llm`) — no manual JSON parsing.

## Stack

- **LLM**: configurable via `LLM_PROVIDER` in `.env` — supports Google Gemini and Groq out of the box (see `config.py`)
- **Orchestration**: LangGraph `StateGraph`
- **Database**: SQLite (swappable for MySQL — both versions of `database.py` follow the same interface)
- **Web app**: FastAPI + Jinja2 templates
- **Lead source**: CSV import or Google Places API (`LEAD_SOURCE` in `.env`)

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # then fill in your actual API keys
python app.py           # or: python -m uvicorn app:app --reload
```

Open http://127.0.0.1:8000

## Project structure

```
├── app.py                  # FastAPI web app
├── graph.py                 # LangGraph pipeline wiring
├── state.py                  # Shared state schema (LeadState)
├── config.py                  # LLM provider + settings
├── database.py                 # SQLite CRM layer
├── reset_db.py                  # Utility to clear the database
├── agents/
│   ├── lead_discovery.py         # Agent 1
│   ├── business_research.py       # Agent 2
│   ├── website_audit.py            # Agent 3
│   ├── competitor_analysis.py       # Agent 4
│   ├── pain_point_detection.py       # Agent 5
│   ├── opportunity_estimation.py      # Agent 6
│   ├── lead_scoring.py                 # Agent 7
│   ├── proposal_generation.py           # Agent 8
│   ├── outreach.py                       # Agent 9
│   ├── crm_agent.py                       # Agent 10
│   ├── followup_agent.py                   # Agent 11
│   └── dashboard_agent.py                   # Agent 12 (NL → SQL over the CRM)
├── templates/                                # Jinja2 HTML templates
├── static/                                     # CSS
└── data/
    └── sample_leads.csv                          # Sample CSV for testing
```

## Environment variables

See `.env.example` for the full list. Required:
- `LLM_PROVIDER` (`google` or `groq`)
- `GOOGLE_API_KEY` or `GROQ_API_KEY` depending on provider
- `LEAD_SOURCE` (`csv` or `google_places`)
- `GOOGLE_PLACES_API_KEY` (only needed for `google_places` mode / Competitor Analysis)

## Notes

- Free-tier LLM APIs have daily quota limits (e.g. Gemini free tier: 20 requests/day). Each lead makes ~7 LLM calls across the pipeline.
- The Dashboard Agent (`agents/dashboard_agent.py`) lets you ask natural-language questions about your leads (e.g. "Which leads have the highest score?") and answers by generating and running SQL against the CRM.
