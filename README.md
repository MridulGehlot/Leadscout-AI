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
contain your local API keys. In Command Prompt, use
`if not exist .env copy .env.example .env`. Start the dashboard:

```powershell
python app.py
```

Open http://127.0.0.1:8000

## React frontend

The Stitch-based React frontend is a separate Vite app in the repository root.
Run the FastAPI backend in one terminal and the frontend in another:

```bash
python3 app.py
npm install
npm run dev
```

Open http://127.0.0.1:5173. Vite proxies `/api` requests to
`http://127.0.0.1:8000` by default, preserving the backend's HTTP-only session
cookie and CSRF flow. Copy `.env.frontend.example` to `.env.local` to override
`VITE_API_BASE_URL` or `VITE_BACKEND_ORIGIN`. The API base should include
`/api` when pointing directly to FastAPI. No password or session secret is
stored in browser storage. When deploying the frontend from another origin, add
that exact origin to the backend `FRONTEND_ORIGINS` comma-separated setting.
The backend allows up to five seconds for graceful shutdown before cancelling
in-flight requests, so Ctrl+C can stop a stalled pipeline run.

## Accounts and private workspaces

- The dashboard redirects signed-out visitors to **Sign in**. Anyone can
  register with an email address and a password of at least 12 characters.
- Each account gets a separate SQLite workspace under `data/workspaces/`.
  The existing `data/leads.db` is preserved as unassigned legacy data; new
  accounts start empty and cannot see it or another account's records.
- Passwords are stored as salted scrypt hashes. Sessions are signed and
  HTTP-only, and form submissions require a CSRF token. A local session secret
  is generated in `data/.session-secret` if `SESSION_SECRET` is blank. Keep
  that file private; use a random secret of at least 32 characters and set
  `SESSION_HTTPS_ONLY=true` when serving the app over HTTPS.
- **Forgot password** sends a single-use link that expires after 30 minutes.
  Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM_EMAIL`, and either
  `SMTP_STARTTLS=true` (default, usually port 587) or `SMTP_USE_SSL=true`
  (usually port 465). Add `SMTP_USERNAME` and `SMTP_PASSWORD` if required by
  your mail server. Set `PUBLIC_BASE_URL` to the URL users can open from their
  email. Without SMTP configuration, sign-in and registration still work, but
  password recovery reports that email delivery is unavailable.
- Registration does not verify email ownership. The app is designed for local
  use; authentication does not replace HTTPS, backups, SMTP security, or
  deployment hardening.

## Using the dashboard

- **Sign in / register:** Create an account to enter its private workspace.
  Sign out from the top bar when finished.
- **Leads:** Search by business, industry, or city; filter by CRM stage; and open
  any lead to review its saved research, evidence, confidence, qualification,
  buying signals, and observation history. The list is paginated.
- **Import a list:** Upload a UTF-8 CSV of up to 500 rows from the Leads page.
  `business_name`, `industry`, and `city` are required columns. `company_size`,
  `address`, `phone`, `email`, and `website` are optional. Imports add or update
  CRM records without using AI requests.
- **Find leads:** Run the research pipeline against your selected source.
  Industry and city filters must match CSV values when using CSV mode. The
  included fictional sample records use `Programming Coaching` and `Indore`. A run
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

## Added completion safeguards

- Lead scores use a transparent deterministic five-factor breakdown weighted
  25/25/20/15/15. Hot/Warm/Cold routing uses 75/50 score thresholds; LLM calls
  no longer assign arbitrary final score numbers.
- Company website text is split into local chunks and ranked with BM25 plus
  deterministic dense subword vectors. Chunks remain scoped to their lead and
  are retrieved with source URLs for research grounding.
- Research can extract named professional roles from same-host public team or
  leadership pages. A result is retained only when its name, role, and quoted
  evidence all match one captured page.
- Outreach campaign drafts can be saved, edited, approved, or rejected.
  Edits return a draft to pending review; contact must be logged manually only
  after a draft is approved.
- Public website fetches validate `http`/`https` URLs and block loopback,
  private, link-local, reserved, and local-host targets. Each redirect is
  revalidated, robots.txt rules and crawl delays are respected, requests are
  paced per host, the connected peer must be globally routable, and responses
  are capped at 2 MB.
- CSV pipeline paths are restricted to `.csv` files inside the project
  `data` directory.
- Dashboard sorting and qualification filtering are available for the lead
  table and CSV export.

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
- RAG uses local BM25 and hashed dense subword vectors; these vectors are
  deterministic lexical representations, not pretrained semantic embeddings.
  Retrieval requires no extra API key, external embedding service, model
  download, or vector database.
- Accounts have separate local SQLite workspaces, but the app has no email
  ownership verification, administrator roles, or multi-device account
  management. Do not expose it to untrusted networks.
- Decision-maker extraction is limited to explicit names and professional
  roles found on a small number of same-host public pages. It does not search
  social networks or verify direct email addresses; review cited page evidence
  before using any result.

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

See `.env.example` for the full list. Required to run AI research:
- `LLM_PROVIDER` (`google`, `groq`, `anthropic`, or `openai`)
- The matching provider API key (for example, `GOOGLE_API_KEY` for Google)

`LEAD_SOURCE` defaults to `csv`. `GOOGLE_PLACES_API_KEY` is only needed when
using Google Places lead discovery.

Password reset additionally requires SMTP settings; `SESSION_SECRET` is
generated locally if left blank. Keep SMTP credentials and the session secret
out of source control.

## Troubleshooting

- **`module 'langchain' has no attribute 'debug'` or `verbose`:** reinstall the
  project's compatible LangChain files with the same Python used to run the
  app: `python -m pip install --force-reinstall --no-deps "langchain==0.3.30"`.
  Then run `python -m pip install -r requirements.txt`.
- **CSV pipeline finds no matches:** check that the industry and city values
  match the CSV rows. The sample file includes `Programming Coaching` and
  `Malls` in `Indore`.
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
