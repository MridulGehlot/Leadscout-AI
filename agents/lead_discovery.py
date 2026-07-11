"""
Agent 1: Lead Discovery

Two modes, controlled by config.LEAD_SOURCE:
  - "csv": reads from a local CSV (great for demoing without any API keys)
  - "google_places": queries the Google Places Text Search API

Either way, output is a list of partially-filled LeadState dicts, ready to be
passed one-by-one into the Business Research Agent.
"""

import csv
import requests
from typing import List
from config import GOOGLE_PLACES_API_KEY, LEAD_SOURCE
from state import LeadState


def discover_from_csv(path: str, industry: str = None, city: str = None) -> List[LeadState]:
    leads = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if industry and row.get("industry", "").lower() != industry.lower():
                continue
            if city and row.get("city", "").lower() != city.lower():
                continue
            leads.append(
                LeadState(
                    business_name=row.get("business_name", "").strip(),
                    industry=row.get("industry", "").strip(),
                    city=row.get("city", "").strip(),
                    company_size=row.get("company_size") or None,
                    address=row.get("address") or None,
                    phone=row.get("phone") or None,
                    website=row.get("website") or None,
                    errors=[],
                )
            )
    return leads


def discover_from_google_places(industry: str, city: str, limit: int = 20) -> List[LeadState]:
    if not GOOGLE_PLACES_API_KEY:
        raise RuntimeError(
            "GOOGLE_PLACES_API_KEY not set. Add it to .env or use LEAD_SOURCE=csv."
        )

    query = f"{industry} in {city}"
    url = "https://maps.googleapis.com/maps/api/place/textsearch/json"
    params = {"query": query, "key": GOOGLE_PLACES_API_KEY}

    leads: List[LeadState] = []
    while url and len(leads) < limit:
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        for place in data.get("results", []):
            if len(leads) >= limit:
                break
            leads.append(
                LeadState(
                    business_name=place.get("name", ""),
                    industry=industry,
                    city=city,
                    address=place.get("formatted_address"),
                    place_id=place.get("place_id"),
                    website=None,  # filled in later via Place Details lookup
                    phone=None,
                    errors=[],
                )
            )

        next_token = data.get("next_page_token")
        if next_token:
            params = {"pagetoken": next_token, "key": GOOGLE_PLACES_API_KEY}
        else:
            url = None

    return leads


def run_lead_discovery(
    industry: str, city: str, company_size: str = None, limit: int = 20, csv_path: str = None
) -> List[LeadState]:
    """Entry point used by the graph / CLI."""
    if LEAD_SOURCE == "google_places":
        leads = discover_from_google_places(industry, city, limit=limit)
    else:
        if not csv_path:
            raise ValueError("csv_path is required when LEAD_SOURCE=csv")
        leads = discover_from_csv(csv_path, industry=industry, city=city)

    if company_size:
        leads = [l for l in leads if l.get("company_size") == company_size]

    return leads[:limit]