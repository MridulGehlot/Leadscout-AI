"""
Central configuration. Nothing else in the project should read os.environ
directly — everything goes through here, so swapping providers later
(e.g. Claude -> OpenAI, SQLite -> Airtable) means editing one file.
"""

import os
from pathlib import Path
from dotenv import load_dotenv
from telemetry import callbacks_for_current_run

load_dotenv()


# --- LLM provider ---
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "google")


def get_llm(temperature: float = 0.3):
    """
    Returns a configured chat model. Defaults to Gemini 3.5 Flash; swap the
    branch below (or set LLM_PROVIDER in .env) to change providers everywhere
    at once.
    """
    provider = os.getenv("LLM_PROVIDER", LLM_PROVIDER)

    if provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=os.getenv("GOOGLE_MODEL", "gemini-3.5-flash"),
            temperature=temperature,
            google_api_key=os.getenv("GOOGLE_API_KEY"),
            request_timeout=30,
            retries=1,
            callbacks=callbacks_for_current_run(),
        )
    elif provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            temperature=temperature,
            api_key=os.getenv("GROQ_API_KEY"),
            default_headers={"User-Agent": "curl/8.7.1"},
            max_retries=2,
            callbacks=callbacks_for_current_run(),
        )
    elif provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
            temperature=temperature,
            api_key=os.getenv("ANTHROPIC_API_KEY"),
            max_retries=2,
            callbacks=callbacks_for_current_run(),
        )
    elif provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=os.getenv("OPENAI_MODEL", "gpt-4o"),
            temperature=temperature,
            api_key=os.getenv("OPENAI_API_KEY"),
            max_retries=2,
            callbacks=callbacks_for_current_run(),
        )
    else:
        raise ValueError(f"Unknown LLM_PROVIDER: {provider}")


# --- Lead source ---
GOOGLE_PLACES_API_KEY = os.getenv("GOOGLE_PLACES_API_KEY")  # optional, used by Lead Discovery Agent
LEAD_SOURCE = os.getenv("LEAD_SOURCE", "csv")  # "csv" | "google_places"

# --- CRM / storage ---
# Currently using SQLite (temporary, while MySQL setup is being sorted out).
DB_PATH = os.getenv("DB_PATH", "data/leads.db")
WORKSPACE_DIR = os.getenv("WORKSPACE_DIR", str(Path(DB_PATH).parent / "workspaces"))
AUTH_DB_PATH = os.getenv(
    "AUTH_DB_PATH", str(Path(DB_PATH).parent / "auth.db")
)

# Authentication and password recovery.
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
SESSION_HTTPS_ONLY = os.getenv("SESSION_HTTPS_ONLY", "false").strip().lower() == "true"
FRONTEND_ORIGINS = tuple(
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
)
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", "")
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "true").strip().lower() == "true"
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "false").strip().lower() == "true"

# MySQL settings kept here for when you switch back - just swap database.py
# and dashboard_agent.py back to the MySQL versions, nothing else changes.
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "leadgen")