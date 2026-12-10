import asyncio
import json
from pathlib import Path

from ..filters import EXCLUDED_TITLES, ROLE_KEYWORDS, filter_jobs, locations
from .single import fetch_jobs

data = Path(__file__).with_name("greenhouse_companies.json")

with data.open(encoding="utf-8") as f:
    COMPANIES = [
        company["board_token"]
        for company in json.load(f)
    ]


async def fetch_all_jobs():
    semaphore = asyncio.Semaphore(10)

    async def fetch(company):
        async with semaphore:
            return await fetch_jobs(company)

    results = await asyncio.gather(
        *(fetch(company) for company in COMPANIES),
        return_exceptions=True
    )

    jobs = []

    for company, result in zip(COMPANIES, results):
        if isinstance(result, Exception):
            print(f"{company}: {result}")
        else:
            jobs.extend(result)

    return jobs


async def fetch_filtered():
    jobs = await fetch_all_jobs()
    return filter_jobs(jobs)
