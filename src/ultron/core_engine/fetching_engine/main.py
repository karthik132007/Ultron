import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable

from .ashby.main import fetch_filtered as fetch_ashby_filtered
from .greenhouse.main import fetch_filtered as fetch_greenhouse_filtered
from .lever.main import fetch_filtered as fetch_lever_filtered
from .workday.main import fetch_filtered as fetch_workday_filtered

logger = logging.getLogger(__name__)

SourceFetcher = Callable[[], Awaitable[list[dict]]]

# Central registry of job sources. Add new sources (e.g. smartrecruiters) here.
JOB_SOURCES: dict[str, SourceFetcher] = {
    "greenhouse": fetch_greenhouse_filtered,
    "lever": fetch_lever_filtered,
    "ashby": fetch_ashby_filtered,
    "workday": fetch_workday_filtered,
}


def register_source(name: str, fetcher: SourceFetcher) -> None:
    """Register or replace a job source fetcher in JOB_SOURCES."""
    key = (name or "").strip().lower()
    if not key:
        raise ValueError("Source name cannot be empty")
    JOB_SOURCES[key] = fetcher


def get_registered_sources() -> list[str]:
    """Return the names of all currently registered job sources."""
    return list(JOB_SOURCES.keys())


def _resolve_sources(sources: Iterable[str] | None) -> list[str]:
    if sources is None:
        return list(JOB_SOURCES.keys())

    selected: list[str] = []
    for raw_name in sources:
        name = (raw_name or "").strip().lower()
        if name not in JOB_SOURCES:
            raise ValueError(f"Unknown job source: {raw_name!r}")
        if name not in selected:
            selected.append(name)
    return selected


async def fetch_all_sources(sources: Iterable[str] | None = None) -> list[dict]:
    """Fetch filtered job listings across all (or selected) registered sources."""
    target_sources = _resolve_sources(sources)
    if not target_sources:
        return []

    results = await asyncio.gather(
        *(JOB_SOURCES[source]() for source in target_sources),
        return_exceptions=True,
    )

    jobs: list[dict] = []
    for source, result in zip(target_sources, results):
        if isinstance(result, Exception):
            logger.warning("Failed to fetch jobs from source %s: %s", source, result)
            print(f"{source}: {result}")
        else:
            jobs.extend(result)

    return jobs


fetch_filtered = fetch_all_sources
