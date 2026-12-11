from langchain.tools import tool

from ultron.agent.tools.db_tools import _serialize
from ultron.db.read import get_jobs


def _cached_jobs(
    *,
    sources: list[str] | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if offset < 0:
        raise ValueError("offset must be non-negative")

    return _serialize(
        get_jobs(
            status=status,
            job_source=",".join(sources) if sources else None,
            limit=limit,
            offset=offset,
            sort_by="created_at",
            sort_order="desc",
        )
    )


@tool(
    "get_greenhouse_listings",
    description=(
        "Read cached Greenhouse listings from the local database only. "
        "Use limit and offset to page through results; this does not fetch live listings."
    ),
)
def get_greenhouse_listings(limit: int = 100, offset: int = 0) -> list[dict]:
    return _cached_jobs(sources=["greenhouse"], limit=limit, offset=offset)


@tool(
    "get_job_listings",
    description=(
        "Read job listings already saved in the local database only; never fetches "
        "from job sites. Optionally filter by source/status and page with limit/offset."
    ),
)
def get_job_listings(
    sources: list[str] | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    return _cached_jobs(sources=sources, status=status, limit=limit, offset=offset)

