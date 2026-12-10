"""Endpoints for starting, observing and stopping the agent."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..agent_controller import AgentBusyError, agent_controller
from .schemas import AgentPromptRequest, AgentRunRequest

router = APIRouter(prefix="/agent", tags=["agent"])


@router.get("/status")
def agent_status() -> dict:
    """Return the agent's current state and the last result."""
    return agent_controller.status()


@router.get("/result")
def agent_result() -> dict:
    """Return only the last agent result."""
    status = agent_controller.status()
    if not status["has_result"]:
        raise HTTPException(status_code=404, detail="No agent result is available")
    return {
        "state": status["state"],
        "started_at": status["started_at"],
        "finished_at": status["finished_at"],
        "result": status["result"],
        "error": status["error"],
    }


@router.post("/run")
async def run_agent(request: AgentRunRequest | None = None) -> dict:
    """Run the discovery/application loop in the background.

    The browser is intentionally left open when the run finishes so the last
    page can be inspected with the browser endpoints and taken over manually.
    """
    request = request or AgentRunRequest()
    try:
        if request.prompt is not None:
            return agent_controller.start_prompt(
                request.prompt,
                close_browser_on_finish=request.close_browser_on_finish,
            )
        return agent_controller.start_loop(
            sites=request.sites,
            limit=request.limit,
            close_browser_on_finish=request.close_browser_on_finish,
        )
    except AgentBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/start")
async def start_agent(request: AgentRunRequest | None = None) -> dict:
    """Alias for ``POST /agent/run``."""
    return await run_agent(request)


@router.post("/prompt")
async def prompt_agent(request: AgentPromptRequest) -> dict:
    """Run a single free-form prompt against the main Ultron agent."""
    try:
        return agent_controller.start_prompt(
            request.prompt,
            close_browser_on_finish=request.close_browser_on_finish,
        )
    except AgentBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/stop")
async def stop_agent(
    close_browser: bool = Query(
        default=False,
        description="Also close the browser after cancelling the agent.",
    ),
) -> dict:
    """Cancel the running agent.

    By default the browser is left open so it can be inspected or controlled
    manually through the ``/browser`` endpoints.
    """
    return await agent_controller.stop(close_browser=close_browser)


@router.post("/reset")
def reset_agent() -> dict:
    """Forget the last completed/failed run and return to idle."""
    try:
        return agent_controller.reset()
    except AgentBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
