import asyncio
import json
from pathlib import Path

from ..filters import EXCLUDED_TITLES, ROLE_KEYWORDS, filter_jobs, locations
from .single import fetch_jobs

DATA_PATH = Path(__file__).with_name("lever_companies.json")


def load_companies(path: Path | None = None) -> list[str]:
    target = path or DATA_PATH
    with target.open(encoding="utf-8") as f:
        return [
            company["board_token"]
            for company in json.load(f)
            if isinstance(company, dict) and company.get("board_token")
        ]


COMPANIES = load_companies()


async def fetch_all_jobs(companies: list[str] | None = None) -> list[dict]:
    target_companies = companies if companies is not None else COMPANIES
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
