"""
SQLite CRM layer (temporary swap-in while MySQL setup is sorted out).

Same upsert_lead() / get_leads_by_stage() interface as the MySQL version,
so nothing else in the project needs to change to use this. When MySQL is
ready, swap this file back and nothing else changes.
"""

import sqlite3
import json
from datetime import datetime, timezone
from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_name TEXT NOT NULL,
    industry TEXT,
    city TEXT,
    website TEXT,
    phone TEXT,
    lead_score INTEGER,
    crm_stage TEXT DEFAULT 'New Lead',
    state_json TEXT,            -- full LeadState snapshot, for audit/debug
    created_at TEXT,
    last_contacted_at TEXT,
    UNIQUE(business_name, city)
);
"""


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets rows be accessed like dicts, e.g. row["crm_stage"]
    return conn


def init_db():
    conn = get_connection()
    conn.execute(SCHEMA)
    conn.commit()
    conn.close()


def upsert_lead(state: dict) -> int:
    """
    Insert a new lead or update an existing one (matched by business_name +
    city, since we don't always have a stable external ID yet). Returns the
    row id.
    """
    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        "SELECT id FROM leads WHERE business_name = ? AND city = ?",
        (state.get("business_name"), state.get("city")),
    )
    row = cur.fetchone()

    now = datetime.now(timezone.utc).isoformat()
    score = state.get("lead_score", {}).get("score") if state.get("lead_score") else None

    if row:
        lead_id = row["id"]
        cur.execute(
            """UPDATE leads SET website=?, phone=?, lead_score=?, crm_stage=?,
               state_json=?, last_contacted_at=? WHERE id=?""",
            (
                state.get("website"),
                state.get("phone"),
                score,
                state.get("crm_stage", "New Lead"),
                json.dumps(state, default=str),
                state.get("last_contacted_at"),
                lead_id,
            ),
        )
    else:
        cur.execute(
            """INSERT INTO leads
               (business_name, industry, city, website, phone, lead_score,
                crm_stage, state_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                state.get("business_name"),
                state.get("industry"),
                state.get("city"),
                state.get("website"),
                state.get("phone"),
                score,
                state.get("crm_stage", "New Lead"),
                json.dumps(state, default=str),
                now,
            ),
        )
        lead_id = cur.lastrowid

    conn.commit()
    conn.close()
    return lead_id


def get_leads_by_stage(stage: str = None):
    conn = get_connection()
    if stage:
        rows = conn.execute("SELECT * FROM leads WHERE crm_stage = ?", (stage,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM leads ORDER BY lead_score DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]