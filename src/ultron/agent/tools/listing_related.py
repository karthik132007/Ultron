from langchain.tools import tool

from ultron.core_engine.fetching_engine import fetch_all_sources
from ultron.core_engine.fetching_engine.greenhouse.main import fetch_filtered
from ultron.core_engine.processing_engine.main import process_jobs


@tool(
    'get_greenhouse_listings',
    description='Get listings from Greenhouse for companies in greenhouse_companies.json. Listings will go through a deduplication and normalization process.',
)
def get_greenhouse_listings():
    return fetch_filtered()


@tool(
    'get_job_listings',
    description='Get normalized and deduplicated listings from all configured job sources (e.g. Greenhouse, Lever, Ashby, Workday).',
)
async def get_job_listings(sources: list[str] | None = None):
    jobs = await fetch_all_sources(sources=sources)
    return process_jobs(jobs)

