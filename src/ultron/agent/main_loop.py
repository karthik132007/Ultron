import asyncio
import json
from pathlib import Path
from urllib.parse import urlparse

from langchain_core.callbacks import AsyncCallbackHandler

from ultron.agent.application_queue import ApplicationQueue
from ultron.agent.grounding import GroundingGuard
from ultron.agent.prompts import (
    get_discovery_site_prompt,
    get_greenhouse_job_prompt,
    get_loop_system_prompt,
)
from ultron.agent.tools.db_tools import db_read_tools
from ultron.agent.tools.loop_tools import application_queue, build_loop_tools
from ultron.backend.models import Job
from ultron.browser.config import DEFAULT_WHITELIST_PATH
from ultron.core_engine.fetching_engine import (
    JOB_SOURCES,
    fetch_all_sources as fetch_filtered,
)
from ultron.core_engine.processing_engine.main import process_jobs
from ultron.db.create import add_job_to_db
from ultron.db.read import count_jobs, get_job_by_url, get_jobs

ATS_DOMAINS = {
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workable.com",
    "myworkdayjobs.com",
    "smartrecruiters.com",
}


def save_processed_jobs(
    processed_jobs: list[dict],
    *,
    fetched_count: int | None = None,
) -> dict:
    counts = {
        "fetched": len(processed_jobs) if fetched_count is None else fetched_count,
        "processed": len(processed_jobs),
        "saved": 0,
        "existing": 0,
        "failed": 0,
    }

    for listing in processed_jobs:
        job_url = listing.get("apply_url") or listing.get("job_url")
        if not job_url:
            counts["failed"] += 1
            continue
        try:
            if get_job_by_url(job_url) is not None:
                counts["existing"] += 1
                continue
            job = Job(
                title=listing.get("title") or "Unknown title",
                company=listing.get("company") or "",
                job_description=listing.get("job_description") or listing.get("description") or "",
                location=listing.get("location") or "",
                job_url=job_url,
                job_source=listing.get("job_source") or listing.get("source") or "greenhouse",
                status="discovered",
                created_at="",
                updated_at="",
            )
            add_job_to_db(job)
            counts["saved"] += 1
        except Exception:
            counts["failed"] += 1

    return counts


async def discover_greenhouse_jobs() -> dict:
    fetched_jobs = await fetch_filtered()
    processed_jobs = process_jobs(fetched_jobs)
    return save_processed_jobs(processed_jobs, fetched_count=len(fetched_jobs))


discover_jobs = discover_greenhouse_jobs


def discovery_sites(whitelist_path: Path | str | None = None) -> list[str]:
    path = Path(whitelist_path) if whitelist_path is not None else DEFAULT_WHITELIST_PATH
    try:
        allowed = json.loads(path.read_text(encoding="utf-8")).get("allowed", [])
    except (OSError, json.JSONDecodeError, AttributeError):
        return []

    sites = []
    for url in allowed:
        hostname = (urlparse(url).hostname or "").lower().rstrip(".")
        if not hostname:
            continue
        if any(hostname == domain or hostname.endswith(f".{domain}") for domain in ATS_DOMAINS):
            continue
        sites.append(url)
    return sites


async def _invoke(
    agent,
    prompt: str,
    callbacks: list[AsyncCallbackHandler] | None = None,
):
    payload = {"messages": [{"role": "user", "content": prompt}]}
    if callbacks is None:
        return await agent.ainvoke(payload)
    return await agent.ainvoke(payload, config={"callbacks": callbacks})


async def run_main_loop(
    *,
    agent_instance=None,
    queue: ApplicationQueue | None = None,
    sites: list[str] | None = None,
    limit: int | None = None,
    browser_closer=None,
    callbacks: list[AsyncCallbackHandler] | None = None,
) -> dict:
    write_queue = queue or application_queue
    grounding_guard = GroundingGuard()
    result = {
        "discovery": None,
        "sites": [],
        "greenhouse_jobs": [],
        "errors": [],
        "final_flush": None,
    }

    try:
        try:
            result["discovery"] = {
                "source": "database",
                "cached": count_jobs(status="discovered"),
                "fetched": 0,
                "saved": 0,
            }
        except Exception as error:
            result["discovery"] = {"error": str(error)}
            result["errors"].append({"phase": "discovery", "error": str(error)})
        write_queue.flush()

        from ultron.core_engine.facts_engine import get_candidate_facts

        facts = get_candidate_facts()
        if agent_instance is None:
            from ultron.agent.agent import build_agent
            from ultron.agent.tools.browser_tools import get_browser_tools

            loop_agent_tools = get_browser_tools(grounding_guard) + db_read_tools + build_loop_tools(
                write_queue,
                grounding_guard,
            )
            agent_instance = build_agent(get_loop_system_prompt(facts), loop_agent_tools)

        site_urls = sites if sites is not None else discovery_sites()
        for site in site_urls:
            grounding_guard.begin_unit(site=site)
            unit_result = {"site": site}
            try:
                response = await _invoke(
                    agent_instance, get_discovery_site_prompt(site), callbacks
                )
                unit_result["response"] = response
            except Exception as error:
                unit_result["error"] = str(error)
                result["errors"].append({"site": site, "error": str(error)})
            try:
                unit_result["flush"] = write_queue.flush()
            except Exception as error:
                unit_result["flush"] = {"error": str(error)}
                result["errors"].append({"site": site, "phase": "flush", "error": str(error)})
            unit_result["grounding"] = grounding_guard.summary()
            result["sites"].append(unit_result)

        stored_jobs = get_jobs(status="discovered", limit=10000)
        ats_sources = set(JOB_SOURCES.keys())
        greenhouse_jobs = [
            job for job in stored_jobs
            if (job.get("job_source") or "").lower() in ats_sources
        ]
        if limit is not None:
            greenhouse_jobs = greenhouse_jobs[:max(0, limit)]
        for job in greenhouse_jobs:
            grounding_guard.begin_unit(job_id=job.get("id"), job_url=job.get("job_url"))
            unit_result = {"job_id": job.get("id")}
            try:
                response = await _invoke(
                    agent_instance, get_greenhouse_job_prompt(job), callbacks
                )
                unit_result["response"] = response
            except Exception as error:
                unit_result["error"] = str(error)
                result["errors"].append({"job_id": job.get("id"), "error": str(error)})
            try:
                unit_result["flush"] = write_queue.flush()
            except Exception as error:
                unit_result["flush"] = {"error": str(error)}
                result["errors"].append({"job_id": job.get("id"), "phase": "flush", "error": str(error)})
            unit_result["grounding"] = grounding_guard.summary()
            result["greenhouse_jobs"].append(unit_result)
    finally:
        if browser_closer is None:
            from ultron.agent.tools.browser_tools import close_browser

            browser_closer = close_browser
        try:
            closed = browser_closer()
            if hasattr(closed, "__await__"):
                await closed
        except Exception as error:
            result["errors"].append({"phase": "browser_cleanup", "error": str(error)})
        try:
            result["final_flush"] = write_queue.flush()
        except Exception as error:
            result["errors"].append({"phase": "final_flush", "error": str(error)})

    return result


def main() -> None:
    asyncio.run(run_main_loop())