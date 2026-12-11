"""Persistent, sanitized agent activity logging."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from ultron.config import get_ultron_home

MAX_LOG_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 3
_LOGGER_NAME = "ultron.agent.activity"


def get_agent_log_path() -> Path:
    return get_ultron_home() / "logs" / "agent.jsonl"


def configure_agent_activity_logging() -> Path:
    log_path = get_agent_log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    for existing in list(logger.handlers):
        if not getattr(existing, "_ultron_agent_activity", False):
            continue
        if not isinstance(existing, RotatingFileHandler):
            continue
        if Path(existing.baseFilename) == log_path.resolve():
            return log_path
        logger.removeHandler(existing)
        existing.close()

    handler = RotatingFileHandler(
        log_path,
        maxBytes=MAX_LOG_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    setattr(handler, "_ultron_agent_activity", True)
    logger.addHandler(handler)
    return log_path


def close_agent_activity_logging() -> None:
    logger = logging.getLogger(_LOGGER_NAME)
    for handler in list(logger.handlers):
        if getattr(handler, "_ultron_agent_activity", False):
            logger.removeHandler(handler)
            handler.close()


def record_agent_event(event: dict[str, Any]) -> None:
    logger = logging.getLogger(_LOGGER_NAME)
    if not any(
        getattr(handler, "_ultron_agent_activity", False)
        for handler in logger.handlers
    ):
        return
    logger.info("%s", json.dumps(event, ensure_ascii=False))
