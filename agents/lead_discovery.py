"""
Agent 1: Lead Discovery

Two modes, controlled by config.LEAD_SOURCE:
  - "csv": reads from a local CSV (great for demoing without any API keys)
  - "google_places": queries the Google Places Text Search API

Either way, output is a list of partially-filled LeadState dicts, ready to be
passed one-by-one into the Business Research Agent.
"""

import csv
import time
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
                    source="csv",
                    source_reference=path,
                    errors=[],
                )
            )
    return leads


def discover_from_google_places(industry: str, city: str, limit: int = 20) -> List[LeadState]:
    if not GOOGLE_PLACES_API_KEY:
        raise RuntimeError(
            "GOOGLE_PLACES_API_KEY not set. Add it to .env or use LEAD_SOURCE=csv."
        )

    leads: List[LeadState] = []
    seen = set()
    queries = (f"{industry} in {city}", f"{industry} near {city}", f"best {industry} {city}")
    for query in queries:
        if len(leads) >= limit:
            break
        url = "https://places.googleapis.com/v1/places:searchText"
        page_token = None
        pages = 0
        while len(leads) < limit and pages < 3:
            body = {
                "textQuery": query,
                "pageSize": min(20, limit - len(leads)),
            }
            if page_token:
                body["pageToken"] = page_token
            resp = requests.post(
                url,
                headers={
                    "X-Goog-Api-Key": GOOGLE_PLACES_API_KEY,
                    "X-Goog-FieldMask": (
                        "places.id,places.displayName,places.formattedAddress,"
                        "places.businessStatus,nextPageToken"
                    ),
                },
                json=body,
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            pages += 1

            for place in data.get("places", []):
                if len(leads) >= limit:
                    break
                place_id = place.get("id")
                display_name = place.get("displayName") or {}
                name = display_name.get("text", "")
                identity = place_id or (
                    name.strip().casefold(),
                    place.get("formattedAddress", "").strip().casefold(),
                )
                if identity in seen:
                    continue
                seen.add(identity)
                leads.append(
                    LeadState(
                        business_name=name,
                        industry=industry,
                        city=city,
                        address=place.get("formattedAddress"),
                        place_id=place_id,
                        business_status=place.get("businessStatus"),
                        source="google_places",
                        source_reference=f"Google Places text search: {query}",
                        source_confidence=0.72,
                        website=None,
                        phone=None,
                        errors=[],
                    )
                )

            page_token = data.get("nextPageToken")
            if not page_token:
                break

    return leads


def enrich_google_place(lead: LeadState) -> LeadState:
    """Fetch corroborating phone, website, rating, and status for a place result."""
    place_id = lead.get("place_id")
    if not place_id or not GOOGLE_PLACES_API_KEY:
        return lead
    response = requests.get(
        f"https://places.googleapis.com/v1/places/{place_id}",
        headers={
            "X-Goog-Api-Key": GOOGLE_PLACES_API_KEY,
            "X-Goog-FieldMask": (
                "nationalPhoneNumber,websiteUri,rating,userRatingCount,"
                "businessStatus,googleMapsUri"
            ),
        },
        timeout=15,
    )
    response.raise_for_status()
    result = response.json()
    lead["phone"] = result.get("nationalPhoneNumber") or lead.get("phone")
    lead["website"] = result.get("websiteUri") or lead.get("website")
    lead["business_status"] = result.get("businessStatus") or lead.get("business_status")
    lead.setdefault("company_facts", {}).update(
        {
            key: result[key]
            for key in ("rating", "userRatingCount")
            if key in result
        }
    )
    observed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    lead["place_evidence"] = [
        {
            "claim": f"{label}: {result[key]}",
            "source": result.get("googleMapsUri") or f"https://maps.google.com/?q=place_id:{place_id}",
            "source_type": "google_places",
            "snippet": f"{label}: {result[key]}",
            "observed_at": observed_at,
            "verified": True,
            "confidence": 0.85,
        }
        for key, label in (
            ("nationalPhoneNumber", "Phone"),
            ("websiteUri", "Website"),
            ("rating", "Google rating"),
            ("userRatingCount", "Google review count"),
            ("businessStatus", "Business status"),
        )
        if result.get(key)
    ]
    return lead


def run_lead_discovery(
    industry: str, city: str, company_size: str = None, limit: int = 20, csv_path: str = None
) -> List[LeadState]:
    """Entry point used by the graph / CLI."""
    if LEAD_SOURCE == "google_places":
        leads = discover_from_google_places(industry, city, limit=limit)
        enriched = []
        for lead in leads:
            try:
                enriched.append(enrich_google_place(lead))
            except requests.RequestException as error:
                lead.setdefault("errors", []).append(
                    f"Google Places details request failed ({type(error).__name__})."
                )
                enriched.append(lead)
        leads = enriched
    else:
        if not csv_path:
            raise ValueError("csv_path is required when LEAD_SOURCE=csv")
        leads = discover_from_csv(csv_path, industry=industry, city=city)

    if company_size:
        leads = [l for l in leads if l.get("company_size") == company_size]

    return leads[:limit]