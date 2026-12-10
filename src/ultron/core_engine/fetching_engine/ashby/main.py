import asyncio
import json
from pathlib import Path

from ..filters import EXCLUDED_TITLES, ROLE_KEYWORDS, filter_jobs, locations
from .single import fetch_jobs

DATA_PATH = Path(__file__).with_name("ashby_companies.json")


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
            token = entry.get("board_token") or entry.get("slug")
            if isinstance(token, str) and token.strip():
                tokens.append(token.strip())
    return tokens


COMPANIES = load_companies()


async def fetch_all_jobs(companies: list[str] | None = None) -> list[dict]:
    target_companies = companies if companies is not None else COMPANIES
    if not target_companies:
        return []

    semaphore = asyncio.Semaphore(10)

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


async def fetch_filtered(companies: list[str] | None = None) -> list[dict]:
    jobs = await fetch_all_jobs(companies=companies)
    return filter_jobs(jobs)
