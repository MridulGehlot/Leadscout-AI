"""Local campaign drafts and non-sending follow-up sequences."""

from datetime import datetime, timedelta, timezone


FOLLOWUP_DELAYS_DAYS = (3, 7, 14)


def build_campaign_draft(lead: dict, channel: str) -> dict:
    import json

    state = json.loads(lead.get("state_json") or "{}")
    signal = next(iter(state.get("buying_signals", [])), None)
    if signal:
        opening = (
            f"I noticed {signal['evidence'].strip().rstrip('.')} and thought "
            f"it might be worth sharing a practical idea with {lead['business_name']}."
        )
    elif lead.get("website"):
        opening = (
            f"I came across {lead['business_name']} while researching "
            f"{lead.get('industry') or 'local businesses'} in {lead.get('city') or 'your area'}."
        )
    else:
        opening = f"I came across {lead['business_name']} and wanted to introduce myself."

    if channel == "email":
        subject = f"A growth idea for {lead['business_name']}"
        message = (
            f"Hello {lead['business_name']} team,\n\n{opening} "
            "Would you be open to a short conversation about ways to improve "
            "your online customer journey?\n\nBest,\n[Your name]"
        )
    elif channel == "linkedin":
        subject = None
        message = (
            f"Hi, I came across {lead['business_name']} in {lead.get('city') or 'your area'}. "
            "I have an idea that may help improve your online customer journey. "
            "Would you be open to connecting?"
        )
    else:
        subject = None
        message = (
            f"Hello, I am reaching out after learning about {lead['business_name']}. "
            "I have a practical idea that may help improve your online customer journey. "
            "Would a short conversation be useful?"
        )

    now = datetime.now(timezone.utc)
    followups = [
        {
            "day": delay,
            "due_at": (now + timedelta(days=delay)).date().isoformat(),
            "status": "draft",
            "message": (
                f"Hello {lead['business_name']} team, just following up on my note. "
                "If improving your online customer journey is a current priority, "
                "I would be happy to share a few ideas. No pressure either way."
            ),
        }
        for delay in FOLLOWUP_DELAYS_DAYS
    ]
    return {"subject": subject, "message": message, "followups": followups}
