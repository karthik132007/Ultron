"""Resolve the persistent Ultron data directory."""

from __future__ import annotations

import os
from pathlib import Path


def get_ultron_home() -> Path:
    """Return ``ULTRON_DATA_DIR`` when set, otherwise ``~/.ultron``."""
    configured = os.getenv("ULTRON_DATA_DIR", "").strip()
    return Path(configured).expanduser() if configured else Path.home() / ".ultron"
