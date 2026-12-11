"""Background control of the Ultron agent.

One process hosts at most one agent run at a time.  The run is executed as an
asyncio task so HTTP requests can inspect progress and cancel it without
blocking the API server.
"""

from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from ultron.agent import main_loop

from .logging_config import record_agent_event

MAX_AGENT_EVENTS = 100
TOOL_HEARTBEAT_INTERVAL_SECONDS = 30


class AgentBusyError(RuntimeError):
    """Raised when a new agent run is requested while another is active."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _json_safe(value: Any) -> Any:
    """Convert agent responses and database rows into JSON-friendly values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        try:
            return _json_safe(value.model_dump())
        except Exception:  # noqa: BLE001 - fall through to a string
            pass
    if hasattr(value, "to_dict"):
        try:
            return _json_safe(value.to_dict())
        except Exception:  # noqa: BLE001 - fall through to a string
            pass
    return str(value)


async def _keep_browser_open() -> None:
    """Browser cleanup callback that deliberately leaves the browser running.

    Leaving the browser open after an agent run lets a human inspect the last
    page (and take over) through the browser endpoints.
    """


async def _close_browser() -> None:
    from ultron.agent.tools.browser_tools import close_browser

    await close_browser()


class AgentProgressHandler(AsyncCallbackHandler):
    """Record sanitized model and tool lifecycle events for the dashboard."""

    def __init__(self, controller: AgentController) -> None:
        self._controller = controller
        self._tool_names: dict[UUID, str] = {}
        self._tool_heartbeat_workers: dict[
            UUID, tuple[threading.Event, threading.Thread]
        ] = {}
        self._tool_heartbeat_lock = threading.Lock()

    def _report_tool_running(
        self,
        tool_name: str,
        started_at: float,
        stop_event: threading.Event,
    ) -> None:
        while not stop_event.wait(TOOL_HEARTBEAT_INTERVAL_SECONDS):
            elapsed = max(1, int(time.monotonic() - started_at))
            self._controller._record_event(
                "tool_running",
                f"Tool still running: {tool_name} ({elapsed}s)",
            )

    async def _stop_tool_heartbeat(self, run_id: UUID) -> None:
        with self._tool_heartbeat_lock:
            worker = self._tool_heartbeat_workers.pop(run_id, None)
        if worker is not None:
            stop_event, thread = worker
            stop_event.set()
            if thread is not threading.current_thread():
                thread.join(timeout=1)

    async def aclose(self) -> None:
        with self._tool_heartbeat_lock:
            workers = list(self._tool_heartbeat_workers.values())
            self._tool_heartbeat_workers.clear()
        for stop_event, _ in workers:
            stop_event.set()
        for _, thread in workers:
            if thread is not threading.current_thread():
                thread.join(timeout=1)

    async def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._controller._record_event("model_started", "Model request started")

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[Any]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._controller._record_event("model_started", "Model request started")

    async def on_llm_end(
        self,
        response: Any,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._controller._record_event("model_completed", "Model response received")

    async def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._controller._record_event(
            "model_failed", f"Model request failed ({type(error).__name__})"
        )

    async def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        name = serialized.get("name")
        tool_name = name if isinstance(name, str) and name else "tool"
        await self._stop_tool_heartbeat(run_id)
        self._tool_names[run_id] = tool_name
        self._controller._record_event("tool_started", f"Tool started: {tool_name}")
        stop_event = threading.Event()
        thread = threading.Thread(
            target=self._report_tool_running,
            args=(tool_name, time.monotonic(), stop_event),
            name=f"ultron-tool-heartbeat-{tool_name}",
            daemon=True,
        )
        with self._tool_heartbeat_lock:
            self._tool_heartbeat_workers[run_id] = (stop_event, thread)
            thread.start()

    async def on_tool_end(
        self,
        output: Any,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        await self._stop_tool_heartbeat(run_id)
        tool_name = self._tool_names.pop(run_id, "tool")
        self._controller._record_event("tool_completed", f"Tool completed: {tool_name}")

    async def on_tool_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        await self._stop_tool_heartbeat(run_id)
        tool_name = self._tool_names.pop(run_id, "tool")
        self._controller._record_event(
            "tool_failed", f"Tool failed: {tool_name} ({type(error).__name__})"
        )


class AgentController:
    """Start, observe and stop the agent in the background."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._state = "idle"
        self._mode: str | None = None
        self._params: dict[str, Any] = {}
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._result: Any = None
        self._error: str | None = None
        self._events: list[dict[str, str]] = []

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _begin(self, mode: str, params: dict[str, Any]) -> None:
        self._state = "running"
        self._mode = mode
        self._params = _json_safe(params)
        self._started_at = _utcnow()
        self._finished_at = None
        self._result = None
        self._error = None
        self._events = []
        self._record_event("run_started", f"{mode.title()} run started")

    def _record_event(self, event_type: str, message: str) -> None:
        event = {
            "timestamp": _iso(_utcnow()) or "",
            "type": event_type,
            "message": message,
        }
        self._events.append(event)
        record_agent_event(event)
        if len(self._events) > MAX_AGENT_EVENTS:
            del self._events[:-MAX_AGENT_EVENTS]

    def _ensure_idle(self) -> None:
        if self.running:
            raise AgentBusyError("An agent run is already in progress")

    def start_loop(
        self,
        *,
        sites: list[str] | None = None,
        limit: int | None = None,
        close_browser_on_finish: bool = False,
    ) -> dict[str, Any]:
        """Run the full discovery/application loop in the background."""
        self._ensure_idle()
        self._begin(
            "loop",
            {
                "sites": sites,
                "limit": limit,
                "close_browser_on_finish": close_browser_on_finish,
            },
        )
        self._task = asyncio.create_task(
            self._run_loop(sites, limit, close_browser_on_finish)
        )
        return self.status()

    def start_prompt(
        self, prompt: str, *, close_browser_on_finish: bool = False
    ) -> dict[str, Any]:
        """Run a one-off prompt against the main Ultron agent."""
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("prompt cannot be empty")
        self._ensure_idle()
        self._begin(
            "prompt",
            {
                "prompt": prompt,
                "close_browser_on_finish": close_browser_on_finish,
            },
        )
        self._task = asyncio.create_task(
            self._run_prompt(prompt, close_browser_on_finish)
        )
        return self.status()

    async def _run_loop(
        self,
        sites: list[str] | None,
        limit: int | None,
        close_browser_on_finish: bool,
    ) -> None:
        progress_handler = AgentProgressHandler(self)
        try:
            result = await main_loop.run_main_loop(
                sites=sites,
                limit=limit,
                callbacks=[progress_handler],
                browser_closer=(
                    _close_browser if close_browser_on_finish else _keep_browser_open
                ),
            )
            self._result = _json_safe(result)
            self._state = "completed"
            self._record_event("run_completed", "Agent run completed")
        except asyncio.CancelledError:
            self._state = "cancelled"
            self._record_event("run_cancelled", "Agent run cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced through the API
            self._state = "failed"
            self._error = f"{type(exc).__name__}: {exc}"
            self._record_event(
                "run_failed", f"Agent run failed ({type(exc).__name__})"
            )
        finally:
            await progress_handler.aclose()
            self._finished_at = _utcnow()

    async def _run_prompt(self, prompt: str, close_browser_on_finish: bool) -> None:
        progress_handler = AgentProgressHandler(self)
        try:
            from ultron.agent.agent import agent

            response = await agent.ainvoke(
                {"messages": [{"role": "user", "content": prompt}]},
                config={"callbacks": [progress_handler]},
            )
            self._result = _json_safe(response)
            self._state = "completed"
            self._record_event("run_completed", "Agent run completed")
        except asyncio.CancelledError:
            self._state = "cancelled"
            self._record_event("run_cancelled", "Agent run cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced through the API
            self._state = "failed"
            self._error = f"{type(exc).__name__}: {exc}"
            self._record_event(
                "run_failed", f"Agent run failed ({type(exc).__name__})"
            )
        finally:
            await progress_handler.aclose()
            if close_browser_on_finish:
                try:
                    await _close_browser()
                except Exception as exc:  # noqa: BLE001 - best effort cleanup
                    self._error = f"{type(exc).__name__}: {exc}"
                    self._record_event(
                        "browser_cleanup_failed",
                        f"Browser cleanup failed ({type(exc).__name__})",
                    )
            self._finished_at = _utcnow()

    async def stop(self, *, close_browser: bool = False) -> dict[str, Any]:
        """Cancel the active run and optionally close the browser too."""
        task = self._task
        if task is not None and not task.done():
            self._state = "stopping"
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001 - keep the API responsive
                self._error = f"{type(exc).__name__}: {exc}"
            if self._state == "stopping":
                self._state = "cancelled"

        if close_browser:
            try:
                await _close_browser()
            except Exception as exc:  # noqa: BLE001 - best effort cleanup
                self._error = f"{type(exc).__name__}: {exc}"
        return self.status()

    def reset(self) -> dict[str, Any]:
        """Clear a finished run so the next status starts from idle."""
        self._ensure_idle()
        self._task = None
        self._state = "idle"
        self._mode = None
        self._params = {}
        self._started_at = None
        self._finished_at = None
        self._result = None
        self._error = None
        self._events = []
        return self.status()

    def status(self) -> dict[str, Any]:
        now = _utcnow()
        elapsed: float | None = None
        if self._started_at is not None:
            end = self._finished_at or now
            elapsed = max(0.0, (end - self._started_at).total_seconds())
        return {
            "state": self._state,
            "running": self.running,
            "mode": self._mode,
            "started_at": _iso(self._started_at),
            "finished_at": _iso(self._finished_at),
            "duration_seconds": elapsed,
            "params": self._params,
            "has_result": self._result is not None,
            "result": self._result,
            "error": self._error,
            "events": list(self._events),
        }


agent_controller = AgentController()
