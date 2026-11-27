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

- **LLM**: configurable via `LLM_PROVIDER` in `.env` — Google Gemini, Groq, Anthropic, or OpenAI
- **Orchestration**: LangGraph `StateGraph`
- **Database**: SQLite (swappable for MySQL — both versions of `database.py` follow the same interface)
- **Web app**: FastAPI + Jinja2 templates
- **Lead source**: CSV or Google Places API (`LEAD_SOURCE` in `.env`)

## Setup

Install the project dependencies:

```powershell
python -m pip install -r requirements.txt
```

If you do not already have a `.env` file, copy the example and add your API key:

```powershell
Copy-Item .env.example .env
```

In Bash, use `cp .env.example .env`. Do not overwrite an existing `.env`; it may
contain your local API keys. Start the dashboard:

```powershell
python app.py
```

Open http://127.0.0.1:8000

## Using the dashboard

- **Leads:** Search by business, industry, or city; filter by CRM stage; and open
  any lead to review its saved research, evidence, confidence, qualification,
  buying signals, and observation history. The list is paginated.
- **Import a list:** Upload a UTF-8 CSV of up to 500 rows from the Leads page.
  `business_name`, `industry`, and `city` are required columns. `company_size`,
  `address`, `phone`, `email`, and `website` are optional. Imports add or update
  CRM records without using AI requests.
- **Find leads:** Run the research pipeline against your selected source.
  Industry and city filters must match CSV values when using CSV mode. A run
  can process up to 100 leads; each lead makes several AI requests, and larger
  runs take longer.
- **Manage stages:** Open a lead and change its CRM stage from the detail page.
- **AI assistant:** Ask natural-language questions about CRM leads. Generated
  SQL is constrained to read-only queries on the leads table.
- **Campaigns:** Select up to 100 leads to create email, LinkedIn, or WhatsApp
  drafts and three scheduled follow-up drafts. Review and send all messages
  manually; this app does not connect to a mail provider or send messages.
- **Analytics:** Record won/lost outcomes and revenue, enter actual campaign
  spend, and view aggregate ROI and pipeline usage metrics. Costs are shown only
  when token prices are configured.
- **Adaptive scoring:** Train a local logistic scoring model from at least six
  manually labeled wins/losses (with both result types). Training accuracy is
  shown; it is not a holdout-set performance estimate.
- **Monitoring:** Manually check up to 100 saved websites and compare readable
  page text to the last successful observation. This is on-demand, not a
  background monitor.
- **Company network:** Rebuild a local relationship list from shared website
  domains and phone numbers; each relationship includes the matching evidence.
- **Market signals:** Manually analyze saved website text for dated, source-linked
  signal matches. This does not search the live web or continuously monitor it.
- **Research planner:** Review missing CRM fields and a capped, advisory list of
  next research actions. Completeness is a checklist, not a claim of truth.
- **Opportunity explorer:** Describe a product and rank leads with inspectable
  keyword, industry, size, signal, and evidence components. Suggested needs are
  hypotheses, not confirmed buying intent.
- **Evaluation lab:** View ranking and evidence-coverage metrics for records
  scored and labeled with manually recorded won/lost outcomes, plus recent
  pipeline usage/cost data when configured.

## Intelligence and data limitations

- Buying signals are rule-based matches in captured website text. Each signal
  includes its source excerpt; it should be reviewed before outreach.
- Opportunity hypotheses use rule-based mappings. Their counter-evidence check
  scans the same captured excerpt rather than independently verifying facts;
  product fit is a keyword/attribute heuristic, not an ML or embedding model.
- Research planning is a finite advisory checklist. It does not trigger
  additional searches automatically. Signal and opportunity history builds
  only when users analyze saved evidence.
- Evaluation metrics are descriptive and use current saved scores plus manually
  labeled outcomes. They are not holdout-set estimates or causal measurements;
  the adaptive scorer's reported accuracy is training accuracy.
- A CSV row is not independently verified. Google Places requires an API key;
  website observations can add a second source but do not prove ownership or
  guarantee current business details.
- Research gaps and confidence are conservative indicators, not factual
  guarantees. A business reported permanently closed by Places is
  disqualified; other incomplete evidence is marked for review.
- Google Places is optional. To use it, set `LEAD_SOURCE=google_places` and
  provide `GOOGLE_PLACES_API_KEY` in `.env`. CSV mode remains available without
  that key. Discovery uses Google Places API (New); enable that API and ensure
  the key's application/API restrictions and project billing allow its requests.
- Change monitoring runs only when requested. It records text differences,
  which can include routine page updates as well as meaningful business
  changes.
- Campaign ROI uses manually entered spend and recorded won revenue. Revenue
  is not automatically attributed to a particular campaign.
- LLM token/cost figures depend on provider-reported usage. Set
  `LLM_INPUT_USD_PER_1M` and `LLM_OUTPUT_USD_PER_1M` to your provider's current
  prices to estimate run costs; no price is assumed by default.

## Project structure

```
├── app.py                  # FastAPI web app
├── graph.py                 # LangGraph pipeline wiring
├── state.py                  # Shared state schema (LeadState)
├── config.py                  # LLM provider + settings
├── database.py                 # SQLite CRM layer
├── intelligence_service.py     # Saved-evidence signal and hypothesis persistence
├── opportunity_engine.py       # Signal extraction, research plans, product fit
├── adaptive.py                 # Outcome-trained local scoring model
├── telemetry.py                # Pipeline usage and cost tracking
├── reset_db.py                  # Utility to clear the database
├── agents/
│   ├── intelligence.py            # Evidence-bounded lead intelligence
│   ├── monitoring.py              # On-demand website change checks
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
- `LLM_PROVIDER` (`google`, `groq`, `anthropic`, or `openai`)
- The matching provider API key (for example, `GOOGLE_API_KEY` for Google)

`LEAD_SOURCE` defaults to `csv`. `GOOGLE_PLACES_API_KEY` is only needed when
using Google Places lead discovery.

## Troubleshooting

- **`module 'langchain' has no attribute 'debug'` or `verbose`:** reinstall the
  project's compatible LangChain files with the same Python used to run the
  app: `python -m pip install --force-reinstall --no-deps "langchain==0.3.30"`.
  Then run `python -m pip install -r requirements.txt`.
- **CSV pipeline finds no matches:** check that the industry and city values
  match the CSV rows. The example file uses `Dental Clinic` and `Lahore`.
- **Google Places discovery fails:** check `LEAD_SOURCE`, the API key, enabled
  Places API, billing, and quota in your Google Cloud project.
- **Adaptive scoring is unavailable:** record at least six outcomes, including
  both won and lost leads with an existing research score.

## Notes

- Free-tier LLM APIs have daily quota limits. Each researched lead makes
  multiple LLM calls across the pipeline.
- The Dashboard Agent (`agents/dashboard_agent.py`) generates read-only SQL
  over the `leads` table to answer questions such as "Which leads have the
  highest score?"
