"""
SQLite CRM layer (temporary swap-in while MySQL setup is sorted out).

Same upsert_lead() / get_leads_by_stage() interface as the MySQL version,
so nothing else in the project needs to change to use this. When MySQL is
ready, swap this file back and nothing else changes.
"""

import sqlite3
import json
import re
import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlparse
from typing import Any

from config import DB_PATH, LLM_PROVIDER, WORKSPACE_DIR

_ACTIVE_DB_PATH: ContextVar[str | None] = ContextVar("leadscout_workspace_db", default=None)


def workspace_db_path(user_id: int) -> str:
    return str(Path(WORKSPACE_DIR) / f"user-{int(user_id)}.db")


@contextmanager
def use_workspace_database(path: str):
    token = _ACTIVE_DB_PATH.set(path)
    try:
        yield
    finally:
        _ACTIVE_DB_PATH.reset(token)


def get_db_path(default: str | None = None) -> str:
    return _ACTIVE_DB_PATH.get() or (default if default is not None else DB_PATH)

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_name TEXT NOT NULL,
    industry TEXT,
    city TEXT,
    company_size TEXT,
    address TEXT,
    website TEXT,
    phone TEXT,
    email TEXT,
    lead_score INTEGER,
    confidence REAL,
    qualification_status TEXT DEFAULT 'review',
    adaptive_score INTEGER,
    source TEXT,
    crm_stage TEXT DEFAULT 'New Lead',
    state_json TEXT,            -- full LeadState snapshot, for audit/debug
    created_at TEXT,
    last_contacted_at TEXT,
    UNIQUE(business_name, city)
);
"""

SUPPORTING_SCHEMA = """
CREATE TABLE IF NOT EXISTS lead_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    value TEXT,
    source TEXT,
    confidence REAL,
    observed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lead_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    detected_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS website_watches (
    lead_id INTEGER PRIMARY KEY REFERENCES leads(id) ON DELETE CASCADE,
    website TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    excerpt TEXT,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    channel TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    spend REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaign_leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    subject TEXT,
    message TEXT NOT NULL,
    followups_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft',
    contacted_at TEXT,
    UNIQUE(campaign_id, lead_id)
);
CREATE TABLE IF NOT EXISTS lead_outcomes (
    lead_id INTEGER PRIMARY KEY REFERENCES leads(id) ON DELETE CASCADE,
    outcome TEXT NOT NULL,
    revenue REAL NOT NULL DEFAULT 0,
    notes TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS company_relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    target_lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    evidence TEXT NOT NULL,
    confidence REAL NOT NULL,
    UNIQUE(source_lead_id, target_lead_id, relation_type)
);
CREATE TABLE IF NOT EXISTS evaluation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    provider TEXT NOT NULL,
    leads_processed INTEGER NOT NULL DEFAULT 0,
    leads_failed INTEGER NOT NULL DEFAULT 0,
    llm_calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL
);
CREATE TABLE IF NOT EXISTS adaptive_model (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    weights_json TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    accuracy REAL NOT NULL,
    trained_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS market_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    signal_type TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    business_implication TEXT NOT NULL,
    next_step TEXT NOT NULL,
    source TEXT NOT NULL,
    evidence TEXT NOT NULL,
    confidence REAL NOT NULL,
    fingerprint TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    UNIQUE(lead_id, fingerprint)
);
CREATE TABLE IF NOT EXISTS opportunity_hypotheses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    signal_id INTEGER NOT NULL REFERENCES market_signals(id) ON DELETE CASCADE,
    opportunity TEXT NOT NULL,
    rationale TEXT NOT NULL,
    supporting_json TEXT NOT NULL,
    contradicting_json TEXT NOT NULL,
    confidence REAL NOT NULL,
    product_match REAL,
    verdict TEXT NOT NULL,
    recommendation TEXT NOT NULL,
    product_key TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    UNIQUE(signal_id, opportunity, product_key)
);
CREATE TABLE IF NOT EXISTS knowledge_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    source TEXT NOT NULL,
    evidence TEXT NOT NULL,
    confidence REAL NOT NULL,
    observed_at TEXT NOT NULL,
    valid_until TEXT
);
CREATE TABLE IF NOT EXISTS lead_score_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    score INTEGER NOT NULL,
    confidence REAL,
    reason TEXT NOT NULL,
    observed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS product_profiles (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    target_industries_json TEXT NOT NULL DEFAULT '[]',
    target_sizes_json TEXT NOT NULL DEFAULT '[]',
    problems_solved_json TEXT NOT NULL DEFAULT '[]',
    technologies_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);
"""


def get_connection():
    db_path = get_db_path()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row  # lets rows be accessed like dicts, e.g. row["crm_stage"]
    return conn


def init_db():
    conn = get_connection()
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(leads)")}
    additions = {
        "company_size": "TEXT",
        "address": "TEXT",
        "email": "TEXT",
        "confidence": "REAL",
        "qualification_status": "TEXT DEFAULT 'review'",
        "adaptive_score": "INTEGER",
        "source": "TEXT",
    }
    for column, definition in additions.items():
        if column not in columns:
            conn.execute(f"ALTER TABLE leads ADD COLUMN {column} {definition}")
    conn.executescript(SUPPORTING_SCHEMA)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS company_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            source TEXT NOT NULL,
            observed_at TEXT,
            UNIQUE(lead_id, chunk_index)
        );
        """
    )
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
        "SELECT * FROM leads WHERE business_name = ? AND city = ?",
        (state.get("business_name"), state.get("city")),
    )
    row = cur.fetchone()

    now = datetime.now(timezone.utc).isoformat()
    score_data = state.get("lead_score") or {}
    score = score_data.get("score")
    confidence = score_data.get("confidence")
    qualification = state.get("qualification") or {}
    qualification_status = qualification.get("status", "review")

    fields = {
        "industry": state.get("industry"),
        "company_size": state.get("company_size"),
        "address": state.get("address"),
        "website": state.get("website"),
        "phone": state.get("phone"),
        "email": state.get("email"),
        "source": state.get("source"),
    }

    if row:
        lead_id = row["id"]
        requested_stage = state.get("crm_stage")
        stage = (
            row["crm_stage"]
            if requested_stage in (None, "New Lead")
            else requested_stage
        ) or "New Lead"
        last_contacted = state.get("last_contacted_at", row["last_contacted_at"])
        snapshot = json.loads(row["state_json"]) if row["state_json"] else {}
        previous_values = dict(row)
        snapshot.update(state)
        for field in fields:
            fields[field] = fields[field] or row[field]
        score = score if score is not None else row["lead_score"]
        confidence = confidence if confidence is not None else row["confidence"]
        qualification_status = (
            qualification_status
            if qualification.get("status")
            else row["qualification_status"]
        )
        snapshot.update(fields)
        snapshot.update({"crm_stage": stage, "last_contacted_at": last_contacted})
        conn.execute(
            """UPDATE leads SET industry=?, company_size=?, address=?, website=?,
               phone=?, email=?, source=?, lead_score=?, confidence=?,
               qualification_status=?, crm_stage=?, state_json=?, last_contacted_at=?
               WHERE id=?""",
            (
                fields["industry"],
                fields["company_size"],
                fields["address"],
                fields["website"],
                fields["phone"],
                fields["email"],
                fields["source"],
                score,
                confidence,
                qualification_status,
                stage,
                json.dumps(snapshot, default=str),
                last_contacted,
                lead_id,
            ),
        )
        if score is not None and score != previous_values["lead_score"]:
            previous_score = previous_values["lead_score"]
            conn.execute(
                """INSERT INTO lead_score_history
                   (lead_id, score, confidence, reason, observed_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    lead_id,
                    score,
                    confidence,
                    "Initial score recorded"
                    if previous_score is None
                    else f"Score changed from {previous_score} to {score}",
                    now,
                ),
            )
        for field in ("website", "phone", "email", "address", "industry"):
            old_value, new_value = previous_values[field], fields[field]
            if old_value and new_value and old_value != new_value:
                conn.execute(
                    """INSERT INTO lead_changes
                       (lead_id, field, old_value, new_value, detected_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (lead_id, field, old_value, new_value, now),
                )
    else:
        stage = state.get("crm_stage", "New Lead")
        state["crm_stage"] = stage
        snapshot = dict(state)
        cursor = conn.execute(
            """INSERT INTO leads
               (business_name, industry, city, company_size, address, website,
                phone, email, source, lead_score, confidence, qualification_status,
                crm_stage, state_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                state.get("business_name"),
                fields["industry"],
                state.get("city"),
                fields["company_size"],
                fields["address"],
                fields["website"],
                fields["phone"],
                fields["email"],
                fields["source"],
                score,
                confidence,
                qualification_status,
                stage,
                json.dumps(snapshot, default=str),
                now,
            ),
        )
        lead_id = cursor.lastrowid
        if score is not None:
            conn.execute(
                """INSERT INTO lead_score_history
                   (lead_id, score, confidence, reason, observed_at)
                   VALUES (?, ?, ?, 'Initial score recorded', ?)""",
                (lead_id, score, confidence, now),
            )

    source = state.get("source") or "import"
    for field in ("business_name", "industry", "city", "address", "phone", "email", "website"):
        value = state.get(field)
        if value:
            conn.execute(
                """INSERT INTO lead_observations
                   (lead_id, field, value, source, confidence, observed_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (lead_id, field, str(value), source, confidence, now),
            )
    conn.commit()
    conn.close()
    state["crm_id"] = lead_id
    return lead_id


def _lead_filters(stage: str = None, search: str = None):
    conditions = []
    values = []
    if stage:
        conditions.append("crm_stage = ?")
        values.append(stage)
    if search:
        conditions.append(
            "(business_name LIKE ? OR industry LIKE ? OR city LIKE ?)"
        )
        values.extend([f"%{search}%"] * 3)
    return (" WHERE " + " AND ".join(conditions) if conditions else ""), values


def get_leads_by_stage(
    stage: str = None,
    search: str = None,
    limit: int = None,
    offset: int = 0,
    sort: str = "score_desc",
    qualification: str = None,
):
    conn = get_connection()
    where, values = _lead_filters(stage, search)
    if qualification:
        qualifier = " WHERE " if not where else " AND "
        where += qualifier + "qualification_status = ?"
        values.append(qualification)
    sort_sql = {
        "score_desc": "lead_score IS NULL, lead_score DESC, business_name COLLATE NOCASE",
        "score_asc": "lead_score IS NULL, lead_score ASC, business_name COLLATE NOCASE",
        "name": "business_name COLLATE NOCASE",
        "city": "city COLLATE NOCASE, business_name COLLATE NOCASE",
        "newest": "created_at DESC",
    }.get(sort, "lead_score IS NULL, lead_score DESC, business_name COLLATE NOCASE")
    query = (
        "SELECT * FROM leads"
        + where
        + " ORDER BY "
        + sort_sql
    )
    if limit is not None:
        query += " LIMIT ? OFFSET ?"
        values.extend([limit, offset])
    rows = conn.execute(query, values).fetchall()
    conn.close()
    leads = [dict(row) for row in rows]
    for lead in leads:
        snapshot = json.loads(lead["state_json"] or "{}")
        signals = snapshot.get("buying_signals") or []
        lead["buying_signal"] = signals[0].get("signal") if signals else None
        lead["research_status"] = (
            "Research complete" if lead["lead_score"] is not None else "Needs research"
        )
    return leads


def get_leads_by_ids(lead_ids: list[int]) -> list[dict]:
    if not lead_ids:
        return []
    placeholders = ",".join("?" for _ in lead_ids)
    conn = get_connection()
    rows = conn.execute(
        f"SELECT * FROM leads WHERE id IN ({placeholders}) ORDER BY business_name COLLATE NOCASE",
        lead_ids,
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def count_leads(
    stage: str = None,
    search: str = None,
    qualification: str = None,
) -> int:
    conn = get_connection()
    where, values = _lead_filters(stage, search)
    if qualification:
        qualifier = " WHERE " if not where else " AND "
        where += qualifier + "qualification_status = ?"
        values.append(qualification)
    row = conn.execute("SELECT COUNT(*) AS total FROM leads" + where, values).fetchone()
    conn.close()
    return row["total"]


def get_lead_stats() -> dict:
    conn = get_connection()
    totals = conn.execute(
        """SELECT COUNT(*) AS total,
                  COALESCE(ROUND(AVG(lead_score)), 0) AS average_score,
                  COALESCE(SUM(CASE WHEN lead_score >= 70 THEN 1 ELSE 0 END), 0) AS hot
           FROM leads"""
    ).fetchone()
    stages = conn.execute(
        "SELECT crm_stage, COUNT(*) AS total FROM leads GROUP BY crm_stage"
    ).fetchall()
    snapshots = conn.execute("SELECT state_json, lead_score FROM leads").fetchall()
    conn.close()
    buying_signals = 0
    researched = 0
    for row in snapshots:
        snapshot = json.loads(row["state_json"] or "{}")
        buying_signals += len(snapshot.get("buying_signals") or [])
        researched += row["lead_score"] is not None
    return {
        "total": totals["total"],
        "average_score": totals["average_score"],
        "hot": totals["hot"],
        "buying_signals": buying_signals,
        "researched": researched,
        "stages": {row["crm_stage"] or "New Lead": row["total"] for row in stages},
    }


def update_lead_stage(lead_id: int, stage: str) -> bool:
    conn = get_connection()
    row = conn.execute(
        "SELECT state_json FROM leads WHERE id = ?", (lead_id,)
    ).fetchone()
    if not row:
        conn.close()
        return False
    snapshot = json.loads(row["state_json"]) if row["state_json"] else {}
    snapshot["crm_stage"] = stage
    conn.execute(
        "UPDATE leads SET crm_stage = ?, state_json = ? WHERE id = ?",
        (stage, json.dumps(snapshot, default=str), lead_id),
    )
    conn.commit()
    conn.close()
    return True


def get_lead_activity(lead_id: int, limit: int = 30) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT field, value, source, confidence, observed_at
           FROM lead_observations WHERE lead_id = ?
           ORDER BY observed_at DESC, id DESC LIMIT ?""",
        (lead_id, limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_recent_changes(limit: int = 100) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT changes.*, leads.business_name, leads.city
           FROM lead_changes AS changes
           JOIN leads ON leads.id = changes.lead_id
           ORDER BY detected_at DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def record_website_check(lead_id: int, website: str, content_hash: str, excerpt: str) -> bool:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    previous = conn.execute(
        "SELECT * FROM website_watches WHERE lead_id = ?", (lead_id,)
    ).fetchone()
    changed = bool(previous and previous["content_hash"] != content_hash)
    if changed:
        conn.execute(
            """INSERT INTO lead_changes
               (lead_id, field, old_value, new_value, detected_at)
               VALUES (?, 'website_content', ?, ?, ?)""",
            (
                lead_id,
                previous["excerpt"] or previous["content_hash"],
                excerpt or content_hash,
                now,
            ),
        )
    conn.execute(
        """INSERT INTO website_watches
           (lead_id, website, content_hash, excerpt, checked_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(lead_id) DO UPDATE SET
               website=excluded.website, content_hash=excluded.content_hash,
               excerpt=excluded.excerpt, checked_at=excluded.checked_at""",
        (lead_id, website, content_hash, excerpt, now),
    )
    conn.commit()
    conn.close()
    return changed


def refresh_company_relationships() -> list[dict]:
    conn = get_connection()
    leads = conn.execute(
        "SELECT id, business_name, website, phone FROM leads ORDER BY id"
    ).fetchall()
    conn.execute("DELETE FROM company_relations")
    excluded_domains = {
        "facebook.com", "instagram.com", "linkedin.com", "google.com",
        "yelp.com", "youtube.com", "wikipedia.org", "example.com",
    }

    def domain_of(url: str | None) -> str | None:
        if not url:
            return None
        domain = (urlparse(url if "://" in url else f"https://{url}").hostname or "").lower()
        domain = domain.removeprefix("www.")
        return domain if domain and domain not in excluded_domains else None

    def phone_of(value: str | None) -> str | None:
        digits = re.sub(r"\D", "", value or "")
        return digits if len(digits) >= 9 else None

    domains: dict[str, list[int]] = {}
    phones: dict[str, list[int]] = {}
    for lead in leads:
        domain = domain_of(lead["website"])
        phone = phone_of(lead["phone"])
        if domain:
            domains.setdefault(domain, []).append(lead["id"])
        if phone:
            phones.setdefault(phone, []).append(lead["id"])

    for domain, lead_ids in domains.items():
        for index, source_id in enumerate(lead_ids):
            for target_id in lead_ids[index + 1:]:
                conn.execute(
                    """INSERT OR IGNORE INTO company_relations
                       (source_lead_id, target_lead_id, relation_type, evidence, confidence)
                       VALUES (?, ?, 'shared_domain', ?, 0.96)""",
                    (
                        source_id,
                        target_id,
                        f"Both list the same website domain: {domain}",
                    ),
                )
    for phone, lead_ids in phones.items():
        for index, source_id in enumerate(lead_ids):
            for target_id in lead_ids[index + 1:]:
                conn.execute(
                    """INSERT OR IGNORE INTO company_relations
                       (source_lead_id, target_lead_id, relation_type, evidence, confidence)
                       VALUES (?, ?, 'shared_phone', ?, 0.9)""",
                    (
                        source_id,
                        target_id,
                        "Both records list the same business phone number",
                    ),
                )
    conn.commit()
    rows = conn.execute(
        """SELECT relations.*, source.business_name AS source_name,
                  target.business_name AS target_name
           FROM company_relations AS relations
           JOIN leads AS source ON source.id = relations.source_lead_id
           JOIN leads AS target ON target.id = relations.target_lead_id
           ORDER BY confidence DESC"""
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_company_relationships() -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT relations.*, source.business_name AS source_name,
                  target.business_name AS target_name
           FROM company_relations AS relations
           JOIN leads AS source ON source.id = relations.source_lead_id
           JOIN leads AS target ON target.id = relations.target_lead_id
           ORDER BY confidence DESC"""
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def create_campaign(name: str, channel: str, leads: list[dict]) -> int:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    cursor = conn.execute(
        "INSERT INTO campaigns (name, channel, created_at) VALUES (?, ?, ?)",
        (name, channel, now),
    )
    campaign_id = cursor.lastrowid
    for lead in leads:
        conn.execute(
            """INSERT OR IGNORE INTO campaign_leads
               (campaign_id, lead_id, subject, message, followups_json)
               VALUES (?, ?, ?, ?, ?)""",
            (
                campaign_id,
                lead["id"],
                lead.get("subject"),
                lead["message"],
                json.dumps(lead.get("followups", [])),
            ),
        )
    conn.commit()
    conn.close()
    return campaign_id


def get_campaigns() -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT campaigns.*, COUNT(campaign_leads.id) AS lead_count,
                  SUM(CASE WHEN campaign_leads.status = 'contacted' THEN 1 ELSE 0 END) AS contacted_count
           FROM campaigns LEFT JOIN campaign_leads ON campaigns.id = campaign_leads.campaign_id
           GROUP BY campaigns.id ORDER BY campaigns.created_at DESC"""
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_campaign(campaign_id: int) -> dict | None:
    conn = get_connection()
    campaign = conn.execute(
        "SELECT * FROM campaigns WHERE id = ?", (campaign_id,)
    ).fetchone()
    if not campaign:
        conn.close()
        return None
    leads = conn.execute(
        """SELECT campaign_leads.*, leads.business_name, leads.industry, leads.city,
                  leads.email, leads.crm_stage, leads.lead_score
           FROM campaign_leads JOIN leads ON leads.id = campaign_leads.lead_id
           WHERE campaign_id = ? ORDER BY leads.business_name COLLATE NOCASE""",
        (campaign_id,),
    ).fetchall()
    conn.close()
    return {
        **dict(campaign),
        "leads": [
            {**dict(lead), "followups": json.loads(lead["followups_json"] or "[]")}
            for lead in leads
        ],
    }


def mark_campaign_contacted(campaign_id: int, lead_id: int) -> bool:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    draft = conn.execute(
        "SELECT status FROM campaign_leads WHERE campaign_id=? AND lead_id=?",
        (campaign_id, lead_id),
    ).fetchone()
    if not draft or draft["status"] != "approved":
        conn.close()
        return False
    cursor = conn.execute(
        """UPDATE campaign_leads SET status='contacted', contacted_at=?
           WHERE campaign_id=? AND lead_id=?""",
        (now, campaign_id, lead_id),
    )
    if cursor.rowcount:
        lead = conn.execute(
            "SELECT crm_stage, state_json FROM leads WHERE id=?", (lead_id,)
        ).fetchone()
        if lead:
            stage = "Contacted" if lead["crm_stage"] == "New Lead" else lead["crm_stage"]
            snapshot = json.loads(lead["state_json"] or "{}")
            snapshot.update({"crm_stage": stage, "last_contacted_at": now})
            conn.execute(
                """UPDATE leads SET crm_stage=?, last_contacted_at=?, state_json=?
                   WHERE id=?""",
                (stage, now, json.dumps(snapshot, default=str), lead_id),
            )
        conn.commit()
    conn.close()
    return cursor.rowcount > 0


def update_campaign_draft(
    campaign_id: int,
    lead_id: int,
    subject: str | None,
    message: str,
    status: str = "draft",
) -> str | None:
    if status not in {"draft", "approved", "rejected", "contacted"}:
        raise ValueError("Unknown outreach draft status.")
    if not message.strip():
        raise ValueError("Outreach message cannot be empty.")
    conn = get_connection()
    conn.execute("BEGIN IMMEDIATE")
    existing = conn.execute(
        """SELECT subject, message FROM campaign_leads
           WHERE campaign_id=? AND lead_id=?""",
        (campaign_id, lead_id),
    ).fetchone()
    if not existing:
        conn.rollback()
        conn.close()
        return None

    normalized_subject = subject.strip() if subject else None
    normalized_message = message.strip()
    edited = (
        existing["subject"] != normalized_subject
        or existing["message"] != normalized_message
    )
    effective_status = "draft" if edited else status
    cursor = conn.execute(
        """UPDATE campaign_leads SET subject=?, message=?, status=?
           WHERE campaign_id=? AND lead_id=?""",
        (normalized_subject, normalized_message, effective_status,
         campaign_id, lead_id),
    )
    conn.commit()
    conn.close()
    return effective_status if cursor.rowcount else None


def update_followup_status(campaign_id: int, lead_id: int, step_index: int, status: str) -> bool:
    if status not in {"draft", "sent", "skipped"}:
        raise ValueError(f"Unknown follow-up status: {status}")
    conn = get_connection()
    row = conn.execute(
        "SELECT followups_json FROM campaign_leads WHERE campaign_id=? AND lead_id=?",
        (campaign_id, lead_id),
    ).fetchone()
    if not row:
        conn.close()
        return False
    followups = json.loads(row["followups_json"] or "[]")
    if step_index < 0 or step_index >= len(followups):
        conn.close()
        return False
    followups[step_index]["status"] = status
    conn.execute(
        """UPDATE campaign_leads SET followups_json=?
           WHERE campaign_id=? AND lead_id=?""",
        (json.dumps(followups), campaign_id, lead_id),
    )
    conn.commit()
    conn.close()
    return True


def update_campaign_spend(campaign_id: int, spend: float) -> bool:
    if spend < 0:
        raise ValueError("Campaign spend cannot be negative.")
    conn = get_connection()
    cursor = conn.execute(
        "UPDATE campaigns SET spend=? WHERE id=?", (spend, campaign_id)
    )
    conn.commit()
    updated = cursor.rowcount > 0
    conn.close()
    return updated


def record_lead_outcome(lead_id: int, outcome: str, revenue: float = 0, notes: str = "") -> bool:
    if outcome not in {"won", "lost", "open"}:
        raise ValueError(f"Unknown outcome: {outcome}")
    if revenue < 0:
        raise ValueError("Revenue cannot be negative.")
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    exists = conn.execute("SELECT id FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not exists:
        conn.close()
        return False
    conn.execute(
        """INSERT INTO lead_outcomes (lead_id, outcome, revenue, notes, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(lead_id) DO UPDATE SET outcome=excluded.outcome,
             revenue=excluded.revenue, notes=excluded.notes, updated_at=excluded.updated_at""",
        (lead_id, outcome, revenue, notes, now),
    )
    conn.commit()
    conn.close()
    return True


def get_lead_outcome(lead_id: int) -> dict | None:
    conn = get_connection()
    row = conn.execute("SELECT * FROM lead_outcomes WHERE lead_id=?", (lead_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_lead_outcomes() -> dict[int, dict]:
    conn = get_connection()
    rows = conn.execute("SELECT * FROM lead_outcomes").fetchall()
    conn.close()
    return {row["lead_id"]: dict(row) for row in rows}


def get_analytics() -> dict:
    conn = get_connection()
    summary = conn.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN outcome='won' THEN 1 ELSE 0 END) AS won,
                  SUM(CASE WHEN outcome='lost' THEN 1 ELSE 0 END) AS lost,
                  COALESCE(SUM(CASE WHEN outcome='won' THEN revenue ELSE 0 END), 0) AS revenue
           FROM lead_outcomes"""
    ).fetchone()
    campaigns = conn.execute(
        """SELECT campaigns.id, campaigns.name, campaigns.channel,
                  campaigns.spend, COUNT(campaign_leads.id) AS leads,
                  SUM(CASE WHEN campaign_leads.status='contacted' THEN 1 ELSE 0 END) AS contacted,
                  COALESCE(SUM(CASE WHEN outcomes.outcome='won' THEN outcomes.revenue ELSE 0 END), 0) AS revenue
           FROM campaigns LEFT JOIN campaign_leads ON campaigns.id=campaign_leads.campaign_id
           LEFT JOIN lead_outcomes AS outcomes ON outcomes.lead_id=campaign_leads.lead_id
           GROUP BY campaigns.id ORDER BY campaigns.created_at DESC"""
    ).fetchall()
    runs = conn.execute(
        "SELECT * FROM evaluation_runs ORDER BY started_at DESC LIMIT 50"
    ).fetchall()
    model = conn.execute("SELECT * FROM adaptive_model WHERE id=1").fetchone()
    conn.close()
    total_spend = sum(row["spend"] for row in campaigns)
    total_revenue = summary["revenue"] or 0
    roi = ((total_revenue - total_spend) / total_spend * 100) if total_spend else None
    return {
        "outcomes": dict(summary),
        "campaigns": [dict(row) for row in campaigns],
        "runs": [dict(row) for row in runs],
        "total_spend": total_spend,
        "roi_percent": roi,
        "model": dict(model) if model else None,
    }


def get_training_examples() -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT leads.lead_score, leads.confidence, leads.state_json,
                  outcomes.outcome
           FROM lead_outcomes AS outcomes
           JOIN leads ON leads.id=outcomes.lead_id
           WHERE outcomes.outcome IN ('won', 'lost') AND leads.lead_score IS NOT NULL"""
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def save_adaptive_model(weights: list[float], sample_count: int, accuracy: float) -> None:
    conn = get_connection()
    conn.execute(
        """INSERT INTO adaptive_model (id, weights_json, sample_count, accuracy, trained_at)
           VALUES (1, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET weights_json=excluded.weights_json,
             sample_count=excluded.sample_count, accuracy=excluded.accuracy,
             trained_at=excluded.trained_at""",
        (
            json.dumps(weights),
            sample_count,
            accuracy,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def update_adaptive_scores(weights: list[float]) -> None:
    from adaptive import lead_features, probability

    conn = get_connection()
    rows = conn.execute("SELECT id, state_json, lead_score, confidence FROM leads").fetchall()
    for row in rows:
        state = json.loads(row["state_json"] or "{}")
        state.setdefault(
            "lead_score",
            {"score": row["lead_score"], "confidence": row["confidence"]},
        )
        features = lead_features(state)
        score = round(probability(features, weights) * 100)
        conn.execute("UPDATE leads SET adaptive_score=? WHERE id=?", (score, row["id"]))
    conn.commit()
    conn.close()


def record_evaluation_run(
    started_at: str,
    leads_processed: int,
    leads_failed: int,
    metrics: dict,
    duration_ms: int,
    cost_usd: float | None = None,
) -> int:
    conn = get_connection()
    cursor = conn.execute(
        """INSERT INTO evaluation_runs
           (started_at, completed_at, provider, leads_processed, leads_failed,
            llm_calls, input_tokens, output_tokens, duration_ms, cost_usd)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            started_at,
            datetime.now(timezone.utc).isoformat(),
            LLM_PROVIDER,
            leads_processed,
            leads_failed,
            metrics.get("calls", 0),
            metrics.get("input_tokens", 0),
            metrics.get("output_tokens", 0),
            duration_ms,
            cost_usd,
        ),
    )
    conn.commit()
    run_id = cursor.lastrowid
    conn.close()
    return run_id


def get_intelligence_leads() -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, business_name, industry, city, company_size, lead_score, confidence, state_json FROM leads"
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def save_market_signals(events: list[dict]) -> int:
    now = datetime.now(timezone.utc).isoformat()
    inserted = 0
    conn = get_connection()
    for event in events:
        canonical = " ".join(event["evidence"].casefold().split())
        fingerprint = hashlib.sha256(
            f"{event['signal_type']}:{canonical}".encode("utf-8")
        ).hexdigest()
        cursor = conn.execute(
            """INSERT OR IGNORE INTO market_signals
               (lead_id, signal_type, title, description, business_implication,
                next_step, source, evidence, confidence, fingerprint, observed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event["lead_id"],
                event["signal_type"],
                event["title"],
                event["description"],
                event["business_implication"],
                event["next_step"],
                event["source"],
                event["evidence"],
                event["confidence"],
                fingerprint,
                event.get("observed_at") or now,
            ),
        )
        if cursor.rowcount:
            signal_id = cursor.lastrowid
            conn.execute(
                """INSERT INTO knowledge_edges
                   (lead_id, subject_type, subject_id, predicate, object_type,
                    object_id, source, evidence, confidence, observed_at)
                   VALUES (?, 'company', ?, 'has_observed_signal', 'signal',
                           ?, ?, ?, ?, ?)""",
                (
                    event["lead_id"],
                    str(event["lead_id"]),
                    str(signal_id),
                    event["source"],
                    event["evidence"],
                    event["confidence"],
                    event.get("observed_at") or now,
                ),
            )
            inserted += 1
    conn.commit()
    conn.close()
    return inserted


def get_market_signals(limit: int = 250) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT signals.*, leads.business_name, leads.industry, leads.city
           FROM market_signals AS signals
           JOIN leads ON leads.id = signals.lead_id
           ORDER BY signals.observed_at DESC, signals.id DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_market_signal_records(limit: int = 1000) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM market_signals ORDER BY observed_at DESC, id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def save_opportunity_hypotheses(
    signal_id: int, hypotheses: list[dict], product_key: str
) -> int:
    conn = get_connection()
    inserted = 0
    for item in hypotheses:
        cursor = conn.execute(
            """INSERT OR IGNORE INTO opportunity_hypotheses
               (lead_id, signal_id, opportunity, rationale, supporting_json,
                contradicting_json, confidence, product_match, verdict,
                recommendation, product_key, observed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                item["lead_id"],
                signal_id,
                item["opportunity"],
                item["rationale"],
                json.dumps(item["supporting_evidence"]),
                json.dumps(item["contradicting_evidence"]),
                item["confidence"],
                item["product_match"],
                item["verdict"],
                item["recommendation"],
                product_key,
                item["observed_at"],
            ),
        )
        inserted += max(0, cursor.rowcount)
        if cursor.rowcount:
            conn.execute(
                """INSERT INTO knowledge_edges
                   (lead_id, subject_type, subject_id, predicate, object_type,
                    object_id, source, evidence, confidence, observed_at)
                   VALUES (?, 'signal', ?, 'may_indicate', 'hypothesis',
                           ?, ?, ?, ?, ?)""",
                (
                    item["lead_id"],
                    str(signal_id),
                    str(cursor.lastrowid),
                    item["event_source"],
                    item["supporting_evidence"][0],
                    item["confidence"],
                    item["observed_at"],
                ),
            )
    conn.commit()
    conn.close()
    return inserted


def get_opportunity_hypotheses(lead_id: int | None = None, limit: int = 250) -> list[dict]:
    conn = get_connection()
    query = """SELECT hypotheses.*, leads.business_name, leads.industry, leads.city,
                      signals.signal_type, signals.title AS signal_title,
                      signals.source AS event_source, signals.evidence AS signal_evidence
               FROM opportunity_hypotheses AS hypotheses
               JOIN leads ON leads.id = hypotheses.lead_id
               JOIN market_signals AS signals ON signals.id = hypotheses.signal_id"""
    values: list[Any] = []
    if lead_id is not None:
        query += " WHERE hypotheses.lead_id = ?"
        values.append(lead_id)
    query += " ORDER BY hypotheses.observed_at DESC, hypotheses.confidence DESC LIMIT ?"
    values.append(limit)
    rows = conn.execute(query, values).fetchall()
    conn.close()
    result = []
    for row in rows:
        item = dict(row)
        item["supporting_evidence"] = json.loads(item.pop("supporting_json"))
        item["contradicting_evidence"] = json.loads(item.pop("contradicting_json"))
        result.append(item)
    return result


def get_product_profile() -> dict | None:
    conn = get_connection()
    row = conn.execute("SELECT * FROM product_profiles WHERE id=1").fetchone()
    conn.close()
    if not row:
        return None
    profile = dict(row)
    for field in (
        "capabilities",
        "target_industries",
        "target_sizes",
        "problems_solved",
        "technologies",
    ):
        profile[field] = json.loads(profile.pop(f"{field}_json") or "[]")
    return profile


def save_product_profile(profile: dict) -> None:
    conn = get_connection()
    conn.execute(
        """INSERT INTO product_profiles
           (id, name, description, capabilities_json, target_industries_json,
            target_sizes_json, problems_solved_json, technologies_json, updated_at)
           VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET name=excluded.name,
             description=excluded.description, capabilities_json=excluded.capabilities_json,
             target_industries_json=excluded.target_industries_json,
             target_sizes_json=excluded.target_sizes_json,
             problems_solved_json=excluded.problems_solved_json,
             technologies_json=excluded.technologies_json, updated_at=excluded.updated_at""",
        (
            profile["name"],
            profile["description"],
            json.dumps(profile["capabilities"]),
            json.dumps(profile["target_industries"]),
            json.dumps(profile["target_sizes"]),
            json.dumps(profile["problems_solved"]),
            json.dumps(profile["technologies"]),
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def get_score_history(lead_id: int, limit: int = 50) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT score, confidence, reason, observed_at FROM lead_score_history
           WHERE lead_id=? ORDER BY observed_at DESC, id DESC LIMIT ?""",
        (lead_id, limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_knowledge_timeline(limit: int = 250) -> list[dict]:
    conn = get_connection()
    signals = conn.execute(
        """SELECT signals.lead_id, signals.observed_at AS timestamp,
                  signals.title AS title, signals.description AS detail,
                  signals.source, signals.confidence, 'signal' AS kind,
                  leads.business_name
           FROM market_signals AS signals JOIN leads ON leads.id=signals.lead_id"""
    ).fetchall()
    changes = conn.execute(
        """SELECT changes.lead_id, changes.detected_at AS timestamp,
                  changes.field || ' changed' AS title,
                  COALESCE(changes.old_value, '—') || ' → ' ||
                    COALESCE(changes.new_value, '—') AS detail,
                  NULL AS source, NULL AS confidence, 'change' AS kind,
                  leads.business_name
           FROM lead_changes AS changes JOIN leads ON leads.id=changes.lead_id"""
    ).fetchall()
    scores = conn.execute(
        """SELECT history.lead_id, history.observed_at AS timestamp,
                  'Lead score updated' AS title, history.reason AS detail,
                  NULL AS source, history.confidence, 'score' AS kind,
                  leads.business_name
           FROM lead_score_history AS history JOIN leads ON leads.id=history.lead_id"""
    ).fetchall()
    conn.close()
    return sorted(
        [dict(row) for row in (*signals, *changes, *scores)],
        key=lambda item: item["timestamp"],
        reverse=True,
    )[:limit]


def get_evaluation_metrics() -> dict:
    conn = get_connection()
    rows = conn.execute(
        """SELECT leads.id, leads.lead_score, leads.state_json, outcomes.outcome
           FROM leads LEFT JOIN lead_outcomes AS outcomes ON outcomes.lead_id=leads.id
           WHERE leads.lead_score IS NOT NULL"""
    ).fetchall()
    conn.close()

    labeled = [row for row in rows if row["outcome"] in {"won", "lost"}]
    ranked = sorted(labeled, key=lambda row: row["lead_score"] or 0, reverse=True)
    top_k = ranked[:10]
    positives = sum(row["outcome"] == "won" for row in labeled)
    true_positives = sum(row["outcome"] == "won" for row in top_k)
    false_positives = sum(
        row["outcome"] == "lost" and (row["lead_score"] or 0) >= 70
        for row in labeled
    )
    false_positive_denominator = sum(row["outcome"] == "lost" for row in labeled)
    verified_leads = 0
    for row in rows:
        snapshot = json.loads(row["state_json"] or "{}")
        if any(item.get("verified") for item in snapshot.get("evidence", [])):
            verified_leads += 1

    return {
        "scored_leads": len(rows),
        "labeled_leads": len(labeled),
        "positive_labels": positives,
        "negative_labels": sum(row["outcome"] == "lost" for row in labeled),
        "evidence_coverage": verified_leads / len(rows) if rows else None,
        "precision_at_10": true_positives / len(top_k) if top_k else None,
        "recall_at_10": true_positives / positives if positives else None,
        "false_positive_rate": (
            false_positives / false_positive_denominator
            if false_positive_denominator
            else None
        ),
        "top_k": len(top_k),
        "note": "Metrics use only manually labeled won/lost leads and current saved evidence; they are descriptive, not an unbiased benchmark.",
    }