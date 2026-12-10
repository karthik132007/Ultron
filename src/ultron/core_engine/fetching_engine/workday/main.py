import asyncio
import json
from pathlib import Path

import httpx

from ..filters import EXCLUDED_TITLES, ROLE_KEYWORDS, filter_jobs, locations
from .single import fetch_job_detail, fetch_jobs

DATA_PATH = Path(__file__).with_name("workday_companies.json")


def load_companies(path: Path | None = None) -> list[str]:
    target = path or DATA_PATH
    if not target.exists():
        return []
    raw_text = target.read_text(encoding="utf-8").strip()
    if not raw_text:
        return []

    entries = json.loads(raw_text)
    if not isinstance(entries, list):
        return []

    tokens: list[str] = []
    for entry in entries:
        if isinstance(entry, str) and entry.strip():
            tokens.append(entry.strip())
        elif isinstance(entry, dict):
            token = entry.get("board_token") or entry.get("api_url")
            if isinstance(token, str) and token.strip():
                tokens.append(token.strip())
    return tokens


COMPANIES = load_companies()


async def fetch_all_jobs(companies: list[str] | None = None) -> list[dict]:
    target_companies = companies if companies is not None else COMPANIES
    if not target_companies:
        return []

    semaphore = asyncio.Semaphore(3)

    async def fetch(company: str):
        async with semaphore:
            return await fetch_jobs(company)

    results = await asyncio.gather(
        *(fetch(company) for company in target_companies),
        return_exceptions=True,
    )

    jobs: list[dict] = []
    for company, result in zip(target_companies, results):
        if isinstance(result, Exception):
            print(f"{company}: {result}")
        else:
            jobs.extend(result)

    return jobs


async def _enrich_descriptions(jobs: list[dict]) -> list[dict]:
    if not jobs:
        return jobs

    semaphore = asyncio.Semaphore(3)

    async with httpx.AsyncClient(timeout=30) as client:
        async def enrich(job: dict):
            if job.get("description") or not job.get("apply_url"):
                return
            async with semaphore:
                try:
                    details = await fetch_job_detail(job["apply_url"], client=client)
                    job.update(details)
                except Exception:
                    pass

        await asyncio.gather(*(enrich(job) for job in jobs))

    return jobs


async def fetch_filtered(
    companies: list[str] | None = None,
    *,
    enrich_descriptions: bool = True,
) -> list[dict]:
    jobs = await fetch_all_jobs(companies=companies)
    filtered = filter_jobs(jobs)
    if enrich_descriptions:
        await _enrich_descriptions(filtered)
    return filtered
