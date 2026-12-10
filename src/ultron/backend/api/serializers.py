"""Small serialization helpers shared by database endpoints."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any


def serialize(value: Any) -> Any:
    """Recursively convert SQLAlchemy values into JSON-friendly values."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [serialize(item) for item in value]
    return value
