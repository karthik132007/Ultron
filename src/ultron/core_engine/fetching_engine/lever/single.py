from datetime import datetime, timezone
from html import unescape

import httpx
from bs4 import BeautifulSoup

BASE_URL = "https://api.lever.co/v0/postings"


def _html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    return BeautifulSoup(unescape(raw_html), "html.parser").get_text(
        separator=" ",
        strip=True,
    )


def scrape_desc(job: dict) -> str:
    parts: list[str] = []

    intro = (job.get("descriptionPlain") or "").strip() or _html_to_text(
        job.get("description") or ""
    )
    if intro:
        parts.append(intro)

    for section in job.get("lists") or []:
        if not isinstance(section, dict):
            continue
        heading = (section.get("text") or "").strip()
        content = _html_to_text(section.get("content") or "")
        section_text = " ".join(part for part in (heading, content) if part)
        if section_text:
            parts.append(section_text)

    additional = (job.get("additionalPlain") or "").strip() or _html_to_text(
        job.get("additional") or ""
    )
    if additional:
        parts.append(additional)

    return " ".join(parts)


def _extract_location(job: dict) -> str:
    categories = job.get("categories") or {}
    found_locations: list[str] = []

    for loc in categories.get("allLocations") or []:
        if isinstance(loc, str):
            cleaned = loc.strip()
            if cleaned and cleaned not in found_locations:
                found_locations.append(cleaned)

    primary = categories.get("location")
    if isinstance(primary, str):
        cleaned = primary.strip()
        if cleaned and cleaned not in found_locations:
            found_locations.insert(0, cleaned)

    location_text = ", ".join(found_locations)
    workplace_type = (job.get("workplaceType") or "").strip().lower()
    if workplace_type == "remote" and "remote" not in location_text.lower():
        location_text = f"{location_text} (Remote)" if location_text else "Remote"

    return location_text


def _format_updated_at(created_at) -> str:
    if isinstance(created_at, (int, float)):
        return datetime.fromtimestamp(created_at / 1000, tz=timezone.utc).isoformat()
    if isinstance(created_at, str) and created_at.strip():
        return created_at.strip()
    return ""


async def fetch_jobs(company: str, client: httpx.AsyncClient | None = None) -> list[dict]:
    url = f"{BASE_URL}/{company}"

    if client is None:
        async with httpx.AsyncClient(timeout=30) as owned_client:
            response = await owned_client.get(url, params={"mode": "json"})
            response.raise_for_status()
    else:
        response = await client.get(url, params={"mode": "json"})
        response.raise_for_status()

    postings = response.json()
    if not isinstance(postings, list):
        return []

    return [
        {
            "external_id": str(job.get("id") or ""),
            "company": company,
            "title": job.get("text") or "",
            "location": _extract_location(job),
            "description": scrape_desc(job),
            "apply_url": job.get("hostedUrl") or job.get("applyUrl") or "",
            "updated_at": _format_updated_at(job.get("createdAt")),
            "source": "lever",
        }
        for job in postings
        if isinstance(job, dict)
    ]
