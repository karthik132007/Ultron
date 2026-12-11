"""Aggregate router included by the FastAPI application."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..agent_controller import AgentBusyError, agent_controller
from . import agent, browser, config, db, fetching, resumes, system

router = APIRouter()
router.include_router(system.router)
router.include_router(agent.router)
router.include_router(browser.router)
router.include_router(db.router)
router.include_router(config.router)
router.include_router(fetching.router)
router.include_router(resumes.router)


@router.post("/run", tags=["agent"])
async def run_agent_legacy() -> dict:
    """Compatibility alias for ``POST /agent/run`` with default options."""
    try:
        return agent_controller.start_loop()
    except AgentBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
