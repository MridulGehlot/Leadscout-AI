"""On-demand website change checks for already known leads."""

import hashlib
import re

from agents.business_research import fetch_website_signals
from database import get_leads_by_stage, record_website_check


def check_monitored_websites(limit: int = 100) -> dict:
    checked = 0
    changed = []
    skipped = 0
    errors = []
    for lead in get_leads_by_stage(limit=limit):
        website = lead.get("website")
        if not website:
            skipped += 1
            continue
        signals = fetch_website_signals(website)
        if signals.get("error"):
            errors.append({"business_name": lead["business_name"], "error": signals["error"]})
            continue
        content = re.sub(r"\s+", " ", signals.get("raw_text", "")).strip()
        if not content:
            errors.append(
                {"business_name": lead["business_name"], "error": "No readable page content"}
            )
            continue
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        excerpt = content[:280]
        changed_since_last_check = record_website_check(
            lead["id"], signals.get("url") or website, digest, excerpt
        )
        checked += 1
        if changed_since_last_check:
            changed.append(lead["business_name"])
    return {
        "checked": checked,
        "changed": changed,
        "skipped": skipped,
        "errors": errors,
    }
