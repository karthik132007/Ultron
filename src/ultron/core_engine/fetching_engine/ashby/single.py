from html import unescape

import httpx
from bs4 import BeautifulSoup

BASE_URL = "https://api.ashbyhq.com/posting-api/job-board"


def _html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    return BeautifulSoup(unescape(raw_html), "html.parser").get_text(
        separator=" ",
        strip=True,
    )


def scrape_desc(job: dict) -> str:
    plain = (job.get("descriptionPlain") or "").strip()
    if plain:
        return plain
    return _html_to_text(job.get("descriptionHtml") or "")


def _extract_location(job: dict) -> str:
    found_locations: list[str] = []

    primary = job.get("location")
    if isinstance(primary, str):
        cleaned = primary.strip()
        if cleaned:
            found_locations.append(cleaned)

    for entry in job.get("secondaryLocations") or []:
        loc = entry.get("location") if isinstance(entry, dict) else entry
        if isinstance(loc, str):
            cleaned = loc.strip()
            if cleaned and cleaned not in found_locations:
                found_locations.append(cleaned)

    location_text = ", ".join(found_locations)
    workplace_type = (job.get("workplaceType") or "").strip().lower()
    is_remote = bool(job.get("isRemote")) or workplace_type == "remote"
    if is_remote and "remote" not in location_text.lower():
        location_text = f"{location_text} (Remote)" if location_text else "Remote"

    return location_text


async def fetch_jobs(company: str, client: httpx.AsyncClient | None = None) -> list[dict]:
    url = f"{BASE_URL}/{company}"

    if client is None:
        async with httpx.AsyncClient(timeout=30) as owned_client:
            response = await owned_client.get(url)
            response.raise_for_status()
    else:
        response = await client.get(url)
        response.raise_for_status()

    payload = response.json()
    if not isinstance(payload, dict):
        return []
    postings = payload.get("jobs") or []
    if not isinstance(postings, list):
        return []

    return [
        {
            "external_id": str(job.get("id") or ""),
            "company": company,
            "title": job.get("title") or "",
            "location": _extract_location(job),
            "description": scrape_desc(job),
            "apply_url": job.get("jobUrl") or job.get("applyUrl") or "",
            "updated_at": (job.get("publishedAt") or "").strip(),
            "source": "ashby",
        }
        for job in postings
        if isinstance(job, dict) and job.get("isListed", True) is not False
    ]
