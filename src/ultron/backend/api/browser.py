"""Browser control and live-view endpoints.

The endpoints operate on the same :class:`BrowserToolbox` the agent uses, so a
human can take over the exact tab and session after stopping the agent.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse

from ultron.agent.tools import browser_tools
from ultron.browser.tools import get_tool_specs

from ..agent_controller import agent_controller
from .schemas import BrowserActionRequest, BrowserInputRequest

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


def _clamp_quality(quality: int) -> int:
    try:
        value = int(quality)
    except (TypeError, ValueError):
        return 60
    return max(10, min(value, 95))


async def _capture_frame(
    page: Any,
    *,
    full_page: bool = False,
    fmt: Literal["png", "jpeg"] = "png",
    quality: int = 60,
) -> bytes:
    if fmt == "png":
        return await page.screenshot(full_page=full_page, type="png")
    try:
        return await page.screenshot(
            full_page=full_page,
            type="jpeg",
            quality=_clamp_quality(quality),
            animations="disabled",
        )
    except TypeError:
        return await page.screenshot(
            full_page=full_page,
            type="jpeg",
            quality=_clamp_quality(quality),
        )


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
async def screenshot(
    full_page: bool = False,
    format: Literal["png", "jpeg"] = Query(default="png"),
    quality: int = Query(default=70, ge=10, le=95),
) -> Response:
    """Return the current page as PNG (default) or JPEG."""
    manager = browser_tools.get_browser_toolbox().manager
    try:
        page = await manager.current_page()
        image = await _capture_frame(
            page, full_page=full_page, fmt=format, quality=quality
        )
        page_url = quote(page.url, safe=":/?#[]@!$&'()*+,;=%")
    except Exception as exc:  # noqa: BLE001 - browser failures are API errors
        raise HTTPException(
            status_code=503, detail=f"Could not capture screenshot: {exc}"
        ) from exc
    return Response(
        content=image,
        media_type=f"image/{format}",
        headers={
            "Cache-Control": "no-store, max-age=0",
            "X-Ultron-Page-Url": page_url,
        },
    )


@router.get("/stream")
async def stream(
    fps: float = Query(default=2.0, ge=0.2, le=15.0),
    full_page: bool = False,
    format: Literal["jpeg", "png"] = Query(default="jpeg"),
    quality: int = Query(default=60, ge=10, le=95),
) -> StreamingResponse:
    """Stream screenshots as an MJPEG feed (``<img src="/browser/stream">``)."""
    interval = 1.0 / _clamp_fps(fps)
    media_header = f"Content-Type: image/{format}\r\n".encode("ascii")

    async def frames():
        manager = browser_tools.get_browser_toolbox().manager
        while True:
            started = time.monotonic()
            try:
                page = await manager.current_page()
                image = await _capture_frame(
                    page, full_page=full_page, fmt=format, quality=quality
                )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - stop streaming on browser failure
                return
            yield (
                b"--frame\r\n"
                + media_header
                + b"Content-Length: "
                + str(len(image)).encode("ascii")
                + b"\r\n\r\n"
                + image
                + b"\r\n"
            )
            elapsed = time.monotonic() - started
            await asyncio.sleep(max(0.03, interval - elapsed))

    return StreamingResponse(
        frames(), media_type="multipart/x-mixed-replace; boundary=frame"
    )


async def _dispatch_input(page: Any, payload: BrowserInputRequest) -> dict[str, Any]:
    """Forward real mouse/keyboard hardware events to the active Playwright page."""
    action = payload.action
    if action == "move":
        if payload.x is None or payload.y is None:
            raise HTTPException(status_code=400, detail="x and y are required for move")
        await page.mouse.move(payload.x, payload.y)
    elif action == "down":
        if payload.x is not None and payload.y is not None:
            await page.mouse.move(payload.x, payload.y)
        await page.mouse.down(button=payload.button, click_count=payload.click_count)
    elif action == "up":
        if payload.x is not None and payload.y is not None:
            await page.mouse.move(payload.x, payload.y)
        await page.mouse.up(button=payload.button, click_count=payload.click_count)
    elif action == "click":
        if payload.x is None or payload.y is None:
            raise HTTPException(status_code=400, detail="x and y are required for click")
        await page.mouse.click(
            payload.x,
            payload.y,
            button=payload.button,
            click_count=payload.click_count,
        )
    elif action == "dblclick":
        if payload.x is None or payload.y is None:
            raise HTTPException(
                status_code=400, detail="x and y are required for dblclick"
            )
        await page.mouse.click(
            payload.x, payload.y, button=payload.button, click_count=2
        )
    elif action == "drag":
        if (
            payload.start_x is None
            or payload.start_y is None
            or payload.x is None
            or payload.y is None
        ):
            raise HTTPException(
                status_code=400,
                detail="start_x, start_y, x, and y are required for drag",
            )
        await page.mouse.move(payload.start_x, payload.start_y)
        await page.mouse.down(button=payload.button)
        await page.mouse.move(payload.x, payload.y, steps=6)
        await page.mouse.up(button=payload.button)
    elif action == "wheel":
        if payload.x is not None and payload.y is not None:
            await page.mouse.move(payload.x, payload.y)
        await page.mouse.wheel(payload.delta_x, payload.delta_y)
    elif action == "key":
        if not payload.key:
            raise HTTPException(status_code=400, detail="key is required for key")
        await page.keyboard.press(payload.key)
    elif action == "keydown":
        if not payload.key:
            raise HTTPException(status_code=400, detail="key is required for keydown")
        await page.keyboard.down(payload.key)
    elif action == "keyup":
        if not payload.key:
            raise HTTPException(status_code=400, detail="key is required for keyup")
        await page.keyboard.up(payload.key)
    elif action == "type":
        if payload.text is None:
            raise HTTPException(status_code=400, detail="text is required for type")
        if len(payload.text) <= 24:
            await page.keyboard.type(payload.text, delay=8)
        else:
            await page.keyboard.insert_text(payload.text)
    return {"ok": True, "action": action, "url": getattr(page, "url", "")}


@router.websocket("/live")
async def live_view(
    websocket: WebSocket,
    fps: float = 4.0,
    full_page: bool = False,
    format: Literal["jpeg", "png"] = "jpeg",
    quality: int = 60,
    force: bool = False,
) -> None:
    """Push live browser frames over WebSocket using CDP screencast when possible."""
    await websocket.accept()
    clamped_fps = _clamp_fps(fps)
    interval = 1.0 / clamped_fps
    clamped_quality = _clamp_quality(quality)

    cdp_session: Any = None
    cdp_page: Any = None
    latest_frame: bytes | None = None
    frame_event = asyncio.Event()

    async def _stop_cdp() -> None:
        nonlocal cdp_session, cdp_page
        if cdp_session is not None:
            try:
                await cdp_session.send("Page.stopScreencast")
            except Exception:  # noqa: BLE001
                pass
            try:
                await cdp_session.detach()
            except Exception:  # noqa: BLE001
                pass
        cdp_session = None
        cdp_page = None

    async def _start_cdp_for(page: Any) -> bool:
        nonlocal cdp_session, cdp_page
        await _stop_cdp()
        if full_page or format != "jpeg":
            return False
        context = getattr(page, "context", None)
        if context is None or not hasattr(context, "new_cdp_session"):
            return False
        try:
            session = await context.new_cdp_session(page)
        except Exception:  # noqa: BLE001
            return False

        async def _ack(sid: int) -> None:
            try:
                await session.send("Page.screencastFrameAck", {"sessionId": sid})
            except Exception:  # noqa: BLE001 - session may already be detached
                pass

        def _on_frame(event: dict[str, Any]) -> None:
            nonlocal latest_frame
            data = event.get("data")
            session_id = event.get("sessionId")
            if data:
                latest_frame = base64.b64decode(data)
                frame_event.set()
            if session_id is not None:
                asyncio.create_task(_ack(session_id))

        session.on("Page.screencastFrame", _on_frame)
        try:
            await session.send(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": clamped_quality,
                    "everyNthFrame": 1,
                },
            )
            cdp_session = session
            cdp_page = page
            return True
        except Exception:  # noqa: BLE001
            try:
                await session.detach()
            except Exception:  # noqa: BLE001
                pass
            return False

    disconnect_event = asyncio.Event()

    async def _watch_disconnect() -> None:
        try:
            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                text_data = msg.get("text")
                if text_data:
                    try:
                        if agent_controller.running and not force:
                            continue
                        req = BrowserInputRequest.model_validate(json.loads(text_data))
                        page = await browser_tools.get_browser_toolbox().manager.current_page()
                        await _dispatch_input(page, req)
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001
            pass
        finally:
            disconnect_event.set()
            frame_event.set()

    watcher_task = asyncio.create_task(_watch_disconnect())

    try:
        while not disconnect_event.is_set():
            manager = browser_tools.get_browser_toolbox().manager
            page = await manager.current_page()

            if not full_page and format == "jpeg":
                if page is not cdp_page or cdp_session is None:
                    started_cdp = await _start_cdp_for(page)
                    if started_cdp:
                        # Send one initial snapshot immediately in case page is static.
                        initial = await _capture_frame(
                            page, full_page=False, fmt="jpeg", quality=clamped_quality
                        )
                        await websocket.send_bytes(initial)
                if cdp_session is not None:
                    try:
                        await asyncio.wait_for(frame_event.wait(), timeout=0.5)
                    except asyncio.TimeoutError:
                        continue
                    if disconnect_event.is_set():
                        break
                    frame_event.clear()
                    payload = latest_frame
                    latest_frame = None
                    if payload is not None:
                        await websocket.send_bytes(payload)
                        await asyncio.sleep(interval)
                    continue

            started = time.monotonic()
            image = await _capture_frame(
                page, full_page=full_page, fmt=format, quality=clamped_quality
            )
            await websocket.send_bytes(image)
            elapsed = time.monotonic() - started
            await asyncio.sleep(max(0.03, interval - elapsed))
    except WebSocketDisconnect:
        return
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - report browser failures to client
        try:
            await websocket.close(code=1011, reason=str(exc)[:120])
        except Exception:  # noqa: BLE001 - socket may already be gone
            pass
    finally:
        watcher_task.cancel()
        try:
            await watcher_task
        except BaseException:
            pass
        await _stop_cdp()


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


@router.post("/input")
async def browser_input(
    request: BrowserInputRequest, force: bool = False
) -> dict:
    """Send direct mouse or keyboard events to the active Playwright page."""
    _ensure_can_control("browser_input", force)
    manager = browser_tools.get_browser_toolbox().manager
    try:
        page = await manager.current_page()
        return await _dispatch_input(page, request)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400, detail=f"Input action failed: {exc}"
        ) from exc
