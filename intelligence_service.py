"""Persist signal and opportunity hypotheses from evidence already in the CRM."""

import hashlib
import json

from database import (
    get_intelligence_leads,
    get_market_signal_records,
    get_product_profile,
    save_market_signals,
    save_opportunity_hypotheses,
)
from opportunity_engine import extract_market_signals, infer_opportunity_hypotheses


def refresh_market_intelligence() -> dict[str, int]:
    leads = get_intelligence_leads()
    events = []
    for lead in leads:
        state = json.loads(lead["state_json"] or "{}")
        events.extend(extract_market_signals(lead["id"], state))

    new_signals = save_market_signals(events)
    profile = get_product_profile()
    product_key = hashlib.sha256(
        json.dumps(profile or {}, sort_keys=True, ensure_ascii=True).encode("utf-8")
    ).hexdigest()

    hypotheses = 0
    for event in get_market_signal_records():
        generated = infer_opportunity_hypotheses(event, profile)
        hypotheses += save_opportunity_hypotheses(
            event["id"], generated, product_key
        )
    return {
        "leads_reviewed": len(leads),
        "signals_found": len(events),
        "new_signals": new_signals,
        "hypotheses_created": hypotheses,
    }
