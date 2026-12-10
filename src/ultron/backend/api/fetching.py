"""Endpoints for running the job fetching engine independently of the full agent loop."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ultron.agent.main_loop import save_processed_jobs
from ultron.core_engine.fetching_engine import (
    fetch_all_sources,
    get_registered_sources,
)
from ultron.core_engine.processing_engine.main import process_jobs

from .schemas import FetchingRunRequest

router = APIRouter(prefix="/fetching", tags=["fetching"])


@router.get("/sources")
def list_fetching_sources() -> dict[str, list[str]]:
    """List all registered job fetching sources (e.g. greenhouse, lever, ashby, workday)."""
    return {"sources": get_registered_sources()}


@router.post("/run")
async def run_fetching_engine(request: FetchingRunRequest | None = None) -> dict[str, Any]:
    """Run only the fetching & processing engine without starting the browser/LLM agent loop."""
    payload = request or FetchingRunRequest()

    try:
        fetched_jobs = await fetch_all_sources(sources=payload.sources)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    processed_jobs = process_jobs(fetched_jobs)

    if payload.save_to_db:
        counts = save_processed_jobs(processed_jobs, fetched_count=len(fetched_jobs))
    else:
        counts = {
            "fetched": len(fetched_jobs),
            "processed": len(processed_jobs),
            "saved": 0,
            "existing": 0,
            "failed": 0,
        }

    used_sources = (
        [source.strip().lower() for source in payload.sources]
        if payload.sources is not None
        else get_registered_sources()
    )

    response: dict[str, Any] = {
        "sources": used_sources,
        "saved_to_db": payload.save_to_db,
        **counts,
    }
    if payload.include_jobs:
        response["jobs"] = processed_jobs
    return response
