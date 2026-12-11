"""Browser control and live-view endpoints.

The endpoints operate on the same :class:`BrowserToolbox` the agent uses, so a
human can take over the exact tab and session after stopping the agent.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from anyio import CancelScope
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from playwright.async_api import async_playwright

from ultron.agent.tools import browser_tools
from ultron.browser.challenges import is_google_sign_in
from ultron.browser.config import (
    browser_provider_settings,
    chrome_for_testing_executable,
    read_saved_browser_provider,
    save_browser_provider,
    system_chrome_executable,
)
from ultron.browser.tools import get_tool_specs, is_read_only

from ..agent_controller import agent_controller
from .schemas import BrowserActionRequest, BrowserInputRequest

router = APIRouter(prefix="/browser", tags=["browser"])

_TOOL_NAMES = {spec["name"] for spec in get_tool_specs()}


class BrowserConfigUpdate(BaseModel):
    provider: Literal["playwright-chromium", "chrome", "chrome-for-testing"]


def _browser_provider(config: Any) -> str | None:
    if config.channel == "chrome":
        return "chrome"
    if config.executable_path:
        executable = str(config.executable_path)
        if "chrome-for-testing" in executable or executable == "/opt/chrome-for-testing/chrome":
            return "chrome-for-testing"
        return None
    return "playwright-chromium"


async def _browser_provider_options() -> list[dict[str, Any]]:
    async with async_playwright() as playwright:
        playwright_available = Path(playwright.chromium.executable_path).is_file()
    return [
        {
            "provider": "playwright-chromium",
            "label": "Playwright Chromium",
            "available": playwright_available,
        },
        {
            "provider": "chrome",
            "label": "Google Chrome",
            "available": system_chrome_executable() is not None,
        },
        {
            "provider": "chrome-for-testing",
            "label": "Chrome for Testing",
            "available": chrome_for_testing_executable() is not None,
        },
    ]


@router.get("/config")
async def get_browser_config() -> dict[str, Any]:
    """Return the selected browser provider and locally available choices."""
    manager = browser_tools.get_browser_toolbox().manager
    return {
        "provider": _browser_provider(manager.config),
        "saved_provider": read_saved_browser_provider(),
        "running": manager.is_running,
        "options": await _browser_provider_options(),
    }


@router.put("/config")
async def update_browser_config(payload: BrowserConfigUpdate) -> dict[str, Any]:
    """Select an installed Chromium provider for the next browser launch."""
    if agent_controller.running:
        raise HTTPException(
            status_code=409,
            detail="Stop the agent before changing the browser provider.",
        )
    options = await _browser_provider_options()
    selected = next(option for option in options if option["provider"] == payload.provider)
    if not selected["available"]:
        raise HTTPException(
            status_code=409,
            detail=f"{selected['label']} is not installed in the Ultron runtime.",
        )

    manager = browser_tools.get_browser_toolbox().manager
    was_already_selected = _browser_provider(manager.config) == payload.provider
    previous_channel = manager.config.channel
    previous_executable = manager.config.executable_path
    try:
        manager.config.channel, manager.config.executable_path = browser_provider_settings(
            payload.provider
        )
        save_browser_provider(payload.provider)
    except (OSError, ValueError) as exc:
        manager.config.channel = previous_channel
        manager.config.executable_path = previous_executable
        raise HTTPException(status_code=500, detail=f"Could not save browser settings: {exc}") from exc

    return {
        "provider": payload.provider,
        "running": manager.is_running,
        "restart_required": manager.is_running and not was_already_selected,
    }


def _ensure_can_control(
    name: str, force: bool, arguments: dict[str, Any] | None = None
) -> None:
    """Prevent human actions from racing with an active agent."""
    if agent_controller.running and not force and not is_read_only(name, arguments or {}):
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
    result = await browser_tools.get_browser_toolbox().call(name, arguments or {}, manual=True)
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
    manager = browser_tools.get_browser_toolbox().manager
    await manager.restart()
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
        try:
            await manager.current_page()
        except Exception:
            return
        while True:
            started = time.monotonic()
            try:
                page = manager.active_page
                if page is None:
                    return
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
    if is_google_sign_in(getattr(page, "url", "")):
        raise HTTPException(
            status_code=409, detail="Authorize Google API access in your system browser."
        )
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
    """Send binary live frames and receive operator input independently."""
    await websocket.accept()
    manager = browser_tools.get_browser_toolbox().manager
    clamped_fps = _clamp_fps(fps)
    interval = 1.0 / clamped_fps
    clamped_quality = _clamp_quality(quality)

    async def send_frame(image: bytes) -> None:
        await asyncio.wait_for(websocket.send_bytes(image), timeout=10)

    async def send_frames() -> None:
        await manager.current_page()
        if not full_page and format == "jpeg":
            async with manager.screencast.subscribe(clamped_fps, clamped_quality) as frames:
                if frames is not None:
                    while True:
                        await send_frame(await frames.get())
                        await asyncio.sleep(interval)

        # Preserve full-page, PNG and conflicting JPEG quality requests.
        while True:
            started = time.monotonic()
            if page := manager.active_page:
                try:
                    image = await _capture_frame(
                        page, full_page=full_page, fmt=format, quality=clamped_quality
                    )
                except Exception:
                    if page is manager.active_page:
                        raise
                else:
                    if page is manager.active_page:
                        await send_frame(image)
            await asyncio.sleep(max(0.03, interval - (time.monotonic() - started)))

    async def receive_input() -> None:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if text := message.get("text"):
                try:
                    _ensure_can_control("browser_input", force)
                    request = BrowserInputRequest.model_validate(json.loads(text))
                    page = await manager.current_page()
                    _ensure_can_control("browser_input", force)
                    await _dispatch_input(page, request)
                except Exception:
                    # The existing binary-only protocol has no input reply channel.
                    continue

    tasks = {asyncio.create_task(send_frames()), asyncio.create_task(receive_input())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close(code=1011, reason="Browser live view unavailable")
        except (RuntimeError, WebSocketDisconnect):
            pass
    finally:
        with CancelScope(shield=True):
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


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
