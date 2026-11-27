"""
Central configuration. Nothing else in the project should read os.environ
directly — everything goes through here, so swapping providers later
(e.g. Claude -> OpenAI, SQLite -> Airtable) means editing one file.
"""

import os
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
            callbacks=callbacks_for_current_run(),
        )
    elif provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            temperature=temperature,
            api_key=os.getenv("GROQ_API_KEY"),
            default_headers={"User-Agent": "curl/8.7.1"},
            callbacks=callbacks_for_current_run(),
        )
    elif provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
            temperature=temperature,
            api_key=os.getenv("ANTHROPIC_API_KEY"),
            callbacks=callbacks_for_current_run(),
        )
    elif provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=os.getenv("OPENAI_MODEL", "gpt-4o"),
            temperature=temperature,
            api_key=os.getenv("OPENAI_API_KEY"),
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

# MySQL settings kept here for when you switch back - just swap database.py
# and dashboard_agent.py back to the MySQL versions, nothing else changes.
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "leadgen")