"""Browser control and live-view endpoints.

The endpoints operate on the same :class:`BrowserToolbox` the agent uses, so a
human can take over the exact tab and session after stopping the agent.
"""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse

from ultron.agent.tools import browser_tools
from ultron.browser.tools import get_tool_specs

from ..agent_controller import agent_controller
from .schemas import BrowserActionRequest

router = APIRouter(prefix="/browser", tags=["browser"])

_READ_ONLY_TOOLS = {
    "browser_status",
    "browser_snapshot",
    "browser_find",
    "browser_extract_text",
    "browser_links",
    "browser_html",
    "browser_screenshot",
    "browser_downloads",
}
_TOOL_NAMES = {spec["name"] for spec in get_tool_specs()}


def _is_read_only(name: str, arguments: dict[str, Any]) -> bool:
    if name == "browser_tabs":
        return (arguments.get("action") or "list") == "list"
    return name in _READ_ONLY_TOOLS


def _ensure_can_control(
    name: str, force: bool, arguments: dict[str, Any] | None = None
) -> None:
    """Prevent human actions from racing with an active agent."""
    if agent_controller.running and not force and not _is_read_only(name, arguments or {}):
        raise HTTPException(
            status_code=409,
            detail=(
                "The agent is running. Stop it with POST /agent/stop (or use "
                "POST /browser/takeover), or pass force=true."
            ),
        )


async def _call(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    if name not in _TOOL_NAMES:
        raise HTTPException(status_code=404, detail=f"Unknown browser tool: {name}")
    _ensure_can_control(name, force, arguments)
    result = await browser_tools.get_browser_toolbox().call(name, arguments or {})
    if not result.get("ok", False):
        raise HTTPException(status_code=400, detail=result)
    return result


def _clamp_fps(fps: float) -> float:
    try:
        value = float(fps)
    except (TypeError, ValueError):
        return 2.0
    return max(0.2, min(value, 15.0))


@router.get("/status")
async def browser_status() -> dict:
    """Return the browser state, active URL, title and open tabs."""
    return await browser_tools.get_browser_toolbox().call("browser_status", {})


@router.get("/tools")
def list_browser_tools() -> list[dict[str, Any]]:
    """List every action accepted by the generic browser action endpoint."""
    return get_tool_specs()


@router.post("/start")
async def start_browser() -> dict:
    """Launch the persistent Chromium profile if it is not running."""
    manager = browser_tools.get_browser_toolbox().manager
    await manager.start()
    return await manager.status()


@router.post("/stop")
async def stop_browser(force: bool = False) -> dict:
    """Close the browser (the agent must be stopped unless ``force`` is set)."""
    if agent_controller.running and not force:
        raise HTTPException(
            status_code=409,
            detail="The agent is running. Stop it first or pass force=true.",
        )
    await browser_tools.close_browser()
    return {"ok": True, "running": False}


@router.post("/restart")
async def restart_browser(force: bool = False) -> dict:
    """Restart the browser and return its fresh status."""
    if agent_controller.running and not force:
        raise HTTPException(
            status_code=409,
            detail="The agent is running. Stop it first or pass force=true.",
        )
    await browser_tools.close_browser()
    manager = browser_tools.get_browser_toolbox().manager
    await manager.start()
    return await manager.status()


@router.post("/takeover")
async def take_browser() -> dict:
    """Stop the agent without closing the browser, then return both states."""
    agent = await agent_controller.stop(close_browser=False)
    browser = await browser_tools.get_browser_toolbox().call("browser_status", {})
    return {"agent": agent, "browser": browser}


@router.get("/snapshot")
async def browser_snapshot(
    max_elements: int = Query(default=250, ge=1, le=2000),
    include_aria: bool = False,
    include_text: bool = False,
    max_text_chars: int = Query(default=8000, ge=100, le=200_000),
) -> dict:
    """Return interactive elements, refs, URL and tabs for the active page."""
    return await _call(
        "browser_snapshot",
        {
            "max_elements": max_elements,
            "include_aria": include_aria,
            "include_text": include_text,
            "max_text_chars": max_text_chars,
        },
    )


@router.get("/tabs")
async def list_tabs() -> dict:
    """List open browser tabs."""
    return await _call("browser_tabs", {"action": "list"})


@router.get("/screenshot")
async def screenshot(full_page: bool = False) -> Response:
    """Return the current page as a PNG.

    This is the view of what the agent currently sees in the browser.
    """
    manager = browser_tools.get_browser_toolbox().manager
    try:
        page = await manager.current_page()
        image = await page.screenshot(full_page=full_page, type="png")
        page_url = quote(page.url, safe=":/?#[]@!$&'()*+,;=%")
    except Exception as exc:  # noqa: BLE001 - browser failures are API errors
        raise HTTPException(
            status_code=503, detail=f"Could not capture screenshot: {exc}"
        ) from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store, max-age=0",
            "X-Ultron-Page-Url": page_url,
        },
    )


@router.get("/stream")
async def stream(
    fps: float = Query(default=2.0, ge=0.2, le=15.0),
    full_page: bool = False,
) -> StreamingResponse:
    """Stream screenshots as an MJPEG feed (``<img src="/browser/stream">``)."""
    interval = 1.0 / _clamp_fps(fps)

    async def frames():
        manager = browser_tools.get_browser_toolbox().manager
        while True:
            try:
                page = await manager.current_page()
                image = await page.screenshot(full_page=full_page, type="png")
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - stop streaming on browser failure
                return
            yield (
                b"--frame\r\n"
                b"Content-Type: image/png\r\n"
                b"Content-Length: "
                + str(len(image)).encode("ascii")
                + b"\r\n\r\n"
                + image
                + b"\r\n"
            )
            await asyncio.sleep(interval)

    return StreamingResponse(
        frames(), media_type="multipart/x-mixed-replace; boundary=frame"
    )


@router.websocket("/live")
async def live_view(
    websocket: WebSocket,
    fps: float = 2.0,
    full_page: bool = False,
) -> None:
    """Push PNG frames over a WebSocket until the client disconnects."""
    await websocket.accept()
    interval = 1.0 / _clamp_fps(fps)
    try:
        while True:
            manager = browser_tools.get_browser_toolbox().manager
            page = await manager.current_page()
            image = await page.screenshot(full_page=full_page, type="png")
            await websocket.send_bytes(image)
            await asyncio.sleep(interval)
    except WebSocketDisconnect:
        return
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - report browser failures to client
        try:
            await websocket.close(code=1011, reason=str(exc)[:120])
        except Exception:  # noqa: BLE001 - socket may already be gone
            pass


@router.post("/action")
async def browser_action(
    request: BrowserActionRequest, force: bool = False
) -> dict:
    """Run any browser tool by name, e.g. ``browser_click``."""
    return await _call(request.name, request.arguments, force=force)


@router.post("/actions/{name}")
async def browser_action_by_name(
    name: str,
    arguments: dict[str, Any] | None = None,
    force: bool = False,
) -> dict:
    """Run ``name`` with the JSON object body as its arguments."""
    return await _call(name, arguments or {}, force=force)


@router.post("/open")
async def open_url(arguments: dict[str, Any], force: bool = False) -> dict:
    """Navigate the active tab (whitelist rules still apply)."""
    return await _call("browser_open", arguments, force=force)


@router.post("/navigate")
async def navigate(arguments: dict[str, Any], force: bool = False) -> dict:
    """Alias for ``POST /browser/open``."""
    return await _call("browser_open", arguments, force=force)


@router.post("/screenshot")
async def take_screenshot(
    arguments: dict[str, Any] | None = None, force: bool = False
) -> dict:
    """Save a screenshot through the browser tool and return its path."""
    return await _call("browser_screenshot", arguments or {}, force=force)


@router.post("/click")
async def click(arguments: dict[str, Any], force: bool = False) -> dict:
    """Click an element by ref/selector/text/role/label."""
    return await _call("browser_click", arguments, force=force)


@router.post("/fill")
async def fill(arguments: dict[str, Any], force: bool = False) -> dict:
    """Replace an input value."""
    return await _call("browser_fill", arguments, force=force)


@router.post("/type")
async def type_text(arguments: dict[str, Any], force: bool = False) -> dict:
    """Type into an input like a human."""
    return await _call("browser_type", arguments, force=force)


@router.post("/press")
async def press(arguments: dict[str, Any], force: bool = False) -> dict:
    """Press a key or key combination."""
    return await _call("browser_press", arguments, force=force)


@router.post("/eval")
async def evaluate(arguments: dict[str, Any], force: bool = False) -> dict:
    """Run JavaScript in the page (powerful escape hatch)."""
    return await _call("browser_eval", arguments, force=force)
