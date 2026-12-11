"""System status, environment information and preferences endpoints."""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ultron.agent.tools import browser_tools
from ultron.config import get_ultron_home
from ultron.db import read as db_read
from ultron.db.connection import DB_PATH

from ..agent_controller import agent_controller
from ..logging_config import LOG_BACKUP_COUNT, get_agent_log_path

router = APIRouter(prefix="/system", tags=["system"])

_STARTED_AT = time.monotonic()
_ULTRON_HOME = get_ultron_home()
_PREFERENCES_PATH = _ULTRON_HOME / "preferences.json"


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _database_stats() -> dict[str, Any]:
    try:
        return {
            "jobs": db_read.count_jobs(),
            "applications": db_read.count_applications(),
        }
    except Exception as exc:  # noqa: BLE001 - DB may not be initialized yet
        return {"error": f"{type(exc).__name__}: {exc}"}


async def _browser_stats() -> dict[str, Any]:
    try:
        result = await browser_tools.get_browser_toolbox().call("browser_status", {})
        if result.get("ok", False):
            result.pop("ok", None)
        return result
    except Exception as exc:  # noqa: BLE001 - browser is optional
        return {"error": f"{type(exc).__name__}: {exc}"}


def _read_preferences() -> dict[str, Any]:
    if not _PREFERENCES_PATH.exists():
        # A fresh install has no preferences file yet; PATCH can create it.
        return {}
    try:
        data = json.loads(_PREFERENCES_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read preferences: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise HTTPException(
            status_code=500, detail="Preferences file does not contain a JSON object"
        )
    return data


def _deep_merge(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def _write_preferences(data: dict[str, Any]) -> None:
    _PREFERENCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = _PREFERENCES_PATH.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(data, indent=4, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(_PREFERENCES_PATH)


@router.get("/health")
async def system_health() -> dict:
    """Liveness probe."""
    return {"status": "ok", "time": _iso_now()}


@router.get("/logs")
def system_logs(
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    """Return recent sanitized agent activity events from the persistent log."""
    log_path = get_agent_log_path()
    entries: deque[dict[str, Any]] = deque(maxlen=limit)
    paths = [
        Path(f"{log_path}.{index}")
        for index in range(LOG_BACKUP_COUNT, 0, -1)
    ] + [log_path]
    try:
        for source in paths:
            if not source.is_file():
                continue
            with source.open(encoding="utf-8") as log_file:
                for line in log_file:
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise HTTPException(
                            status_code=500,
                            detail="Agent activity log contains invalid JSON",
                        ) from exc
                    if not isinstance(entry, dict):
                        raise HTTPException(
                            status_code=500,
                            detail="Agent activity log contains an invalid entry",
                        )
                    entries.append(entry)
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read agent activity log: {exc}"
        ) from exc

    return {"file": "logs/agent.jsonl", "entries": list(entries)}


@router.get("/status")
async def system_status() -> dict:
    """Aggregate agent, browser and database status."""
    return {
        "time": _iso_now(),
        "uptime_seconds": round(time.monotonic() - _STARTED_AT, 3),
        "agent": agent_controller.status(),
        "browser": await _browser_stats(),
        "database": _database_stats(),
    }


@router.get("/info")
def system_info() -> dict:
    """Describe paths, versions and configured capabilities (no secrets)."""
    try:
        from importlib.metadata import version

        package_version = version("ultron")
    except Exception:  # noqa: BLE001 - source checkout may not be installed
        package_version = "0.1.0"

    try:
        browser_config = browser_tools.get_browser_toolbox().manager.config
        browser_info = {
            "headless": browser_config.headless,
            "profile": str(browser_config.user_data_dir),
            "downloads": str(browser_config.downloads_dir),
            "screenshots": str(browser_config.screenshots_dir),
            "whitelist": str(browser_config.whitelist_path),
            "enforce_whitelist": browser_config.enforce_whitelist,
            "stealth": browser_config.stealth,
        }
    except Exception as exc:  # noqa: BLE001
        browser_info = {"error": f"{type(exc).__name__}: {exc}"}

    return {
        "name": "Ultron",
        "version": package_version,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "working_directory": os.getcwd(),
        "ultron_home": str(_ULTRON_HOME),
        "database_path": str(DB_PATH),
        "preferences_path": str(_PREFERENCES_PATH),
        "browser": browser_info,
        "environment": {
            "deepseek_configured": bool(os.getenv("DEEPSEEK_API_KEY")),
            "vision_provider": os.getenv("ULTRON_VISION_PROVIDER") or None,
            "cors_origins": os.getenv("ULTRON_CORS_ORIGINS") or None,
        },
    }


@router.get("/preferences")
def get_preferences() -> dict:
    """Read ``~/.ultron/preferences.json``."""
    return _read_preferences()


@router.patch("/preferences")
def update_preferences(updates: dict[str, Any]) -> dict:
    """Deep-merge the supplied object into preferences and save it."""
    preferences = _read_preferences()
    _deep_merge(preferences, updates)
    _write_preferences(preferences)
    return preferences
