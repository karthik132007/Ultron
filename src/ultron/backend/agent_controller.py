"""Background control of the Ultron agent.

One process hosts at most one agent run at a time.  The run is executed as an
asyncio task so HTTP requests can inspect progress and cancel it without
blocking the API server.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from ultron.agent import main_loop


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
        try:
            result = await main_loop.run_main_loop(
                sites=sites,
                limit=limit,
                browser_closer=(
                    _close_browser if close_browser_on_finish else _keep_browser_open
                ),
            )
            self._result = _json_safe(result)
            self._state = "completed"
        except asyncio.CancelledError:
            self._state = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced through the API
            self._state = "failed"
            self._error = f"{type(exc).__name__}: {exc}"
        finally:
            self._finished_at = _utcnow()

    async def _run_prompt(self, prompt: str, close_browser_on_finish: bool) -> None:
        try:
            from ultron.agent.agent import agent

            response = await agent.ainvoke(
                {"messages": [{"role": "user", "content": prompt}]}
            )
            self._result = _json_safe(response)
            self._state = "completed"
        except asyncio.CancelledError:
            self._state = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced through the API
            self._state = "failed"
            self._error = f"{type(exc).__name__}: {exc}"
        finally:
            if close_browser_on_finish:
                try:
                    await _close_browser()
                except Exception as exc:  # noqa: BLE001 - best effort cleanup
                    self._error = f"{type(exc).__name__}: {exc}"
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
        }


agent_controller = AgentController()
