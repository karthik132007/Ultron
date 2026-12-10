"""Database API aggregation and agent-write queue controls."""

from __future__ import annotations

from fastapi import APIRouter

from ultron.agent.tools import loop_tools
from ultron.db import read as db_read

from . import applications, jobs

router = APIRouter(prefix="/db", tags=["database"])
router.include_router(jobs.router)
router.include_router(applications.router)


@router.get("/stats")
def database_stats() -> dict:
    """Return row counts for the two tables."""
    return {
        "jobs": db_read.count_jobs(),
        "applications": db_read.count_applications(),
    }


@router.get("/queue")
def queue_status() -> dict:
    """Return the number of agent database writes waiting to be flushed."""
    return {"pending": loop_tools.application_queue.pending_count}


@router.post("/queue/flush")
def flush_queue() -> dict:
    """Durably write queued agent updates to SQLite now."""
    return loop_tools.application_queue.flush()
