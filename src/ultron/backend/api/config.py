"""Endpoints for reading and updating configuration and data files in ``~/.ultron``."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response

from ultron.config import get_ultron_home

from .schemas import ConfigFileWriteRequest

router = APIRouter(prefix="/config", tags=["config"])

_ULTRON_HOME = get_ultron_home()

_PROTECTED_FILES = {"db.db", "db.db-wal", "db.db-shm"}
_PROTECTED_DIRS = {"bin", "browser_profile"}
_PROTECTED_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
_RUNTIME_DIRS = {"logs", "screenshots", "downloads"}


def _ultron_root() -> Path:
    return _ULTRON_HOME.resolve()


def _validate_relative_parts(raw_path: str) -> PurePosixPath:
    cleaned = (raw_path or "").replace("\\", "/").strip()
    if not cleaned or "\x00" in cleaned:
        raise HTTPException(status_code=400, detail="File path cannot be empty")
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise HTTPException(status_code=400, detail="File path must be relative to ~/.ultron")

    parts = [part for part in cleaned.split("/") if part != ""]
    if not parts or any(part in {".", ".."} for part in parts):
        raise HTTPException(status_code=400, detail="Invalid relative file path")

    return PurePosixPath(*parts)


def _is_protected(rel: PurePosixPath) -> bool:
    posix = rel.as_posix()
    if posix in _PROTECTED_FILES:
        return True
    if rel.parts and rel.parts[0] in _PROTECTED_DIRS:
        return True
    if rel.suffix.lower() in _PROTECTED_SUFFIXES:
        return True
    return False


def _resolve_ultron_file(file_path: str) -> tuple[Path, str]:
    rel = _validate_relative_parts(file_path)
    if _is_protected(rel):
        raise HTTPException(
            status_code=403,
            detail=f"Access to protected path {rel.as_posix()!r} is forbidden",
        )

    root = _ultron_root()
    candidate = (root / Path(*rel.parts)).resolve()
    if candidate == root or not candidate.is_relative_to(root):
        raise HTTPException(status_code=403, detail="Path escapes ~/.ultron directory")
    return candidate, rel.as_posix()


def _resolve_ultron_dir(subdir: str | None) -> Path:
    root = _ultron_root()
    if not subdir or not subdir.strip():
        return root

    rel = _validate_relative_parts(subdir)
    if rel.parts[0] in _PROTECTED_DIRS:
        raise HTTPException(
            status_code=403,
            detail=f"Access to protected directory {rel.parts[0]!r} is forbidden",
        )
    candidate = (root / Path(*rel.parts)).resolve()
    if not candidate.is_relative_to(root):
        raise HTTPException(status_code=403, detail="Path escapes ~/.ultron directory")
    return candidate


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _read_json(path: Path, *, default: Any = None, expected_type: type | tuple[type, ...] | None = None) -> Any:
    if not path.exists():
        if default is not None:
            return copy.deepcopy(default)
        raise HTTPException(status_code=404, detail=f"Config file {path.name!r} not found")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read {path.name}: {exc}"
        ) from exc
    if expected_type is not None and not isinstance(data, expected_type):
        raise HTTPException(
            status_code=500,
            detail=f"Config file {path.name!r} has unexpected JSON type {type(data).__name__}",
        )
    return data


def _write_json(path: Path, data: Any) -> None:
    _atomic_write_text(path, json.dumps(data, indent=4, ensure_ascii=False) + "\n")


def _deep_merge(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


@router.get("/preferences")
def get_preferences() -> dict[str, Any]:
    """Read ``~/.ultron/preferences.json``."""
    return _read_json(
        _ULTRON_HOME / "preferences.json",
        default={},
        expected_type=dict,
    )


@router.put("/preferences")
def replace_preferences(payload: dict[str, Any]) -> dict[str, Any]:
    """Replace ``~/.ultron/preferences.json`` with the supplied JSON object."""
    _write_json(_ULTRON_HOME / "preferences.json", payload)
    return payload


@router.patch("/preferences")
def patch_preferences(updates: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge updates into ``~/.ultron/preferences.json``."""
    path = _ULTRON_HOME / "preferences.json"
    preferences = _read_json(path, default={}, expected_type=dict)
    _deep_merge(preferences, updates)
    _write_json(path, preferences)
    return preferences


@router.get("/skills")
def get_skills() -> list[Any] | dict[str, Any]:
    """Read ``~/.ultron/facts/skills.json``."""
    return _read_json(
        _ULTRON_HOME / "facts" / "skills.json",
        default=[],
        expected_type=(list, dict),
    )


@router.put("/skills")
def replace_skills(payload: list[Any] | dict[str, Any]) -> list[Any] | dict[str, Any]:
    """Replace ``~/.ultron/facts/skills.json``."""
    _write_json(_ULTRON_HOME / "facts" / "skills.json", payload)
    return payload


@router.get("/projects")
def get_projects() -> list[Any] | dict[str, Any]:
    """Read ``~/.ultron/facts/projects.json``."""
    return _read_json(
        _ULTRON_HOME / "facts" / "projects.json",
        default=[],
        expected_type=(list, dict),
    )


@router.put("/projects")
def replace_projects(payload: list[Any] | dict[str, Any]) -> list[Any] | dict[str, Any]:
    """Replace ``~/.ultron/facts/projects.json``."""
    _write_json(_ULTRON_HOME / "facts" / "projects.json", payload)
    return payload


@router.get("/files")
def list_ultron_files(
    subdir: str | None = Query(
        default=None,
        description="Optional subdirectory relative to ~/.ultron (e.g. 'facts' or 'data/resumes').",
    ),
    include_runtime: bool = Query(
        default=False,
        description="Include logs, downloads, and screenshots directories.",
    ),
) -> dict[str, Any]:
    """List editable files inside ``~/.ultron``."""
    root = _ultron_root()
    target_dir = _resolve_ultron_dir(subdir)
    if not target_dir.exists():
        return {"root": str(root), "files": []}
    if not target_dir.is_dir():
        raise HTTPException(status_code=400, detail="Specified subdir is not a directory")

    entries: list[dict[str, Any]] = []
    for path in sorted(target_dir.rglob("*")):
        if not path.is_file():
            continue
        try:
            resolved = path.resolve()
            rel = PurePosixPath(*resolved.relative_to(root).parts)
        except (OSError, ValueError):
            continue
        if _is_protected(rel):
            continue
        if not include_runtime and rel.parts and rel.parts[0] in _RUNTIME_DIRS:
            continue

        stat = resolved.stat()
        entries.append({
            "path": rel.as_posix(),
            "size_bytes": stat.st_size,
            "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            "is_json": resolved.suffix.lower() == ".json",
        })

    return {"root": str(root), "files": entries}


@router.get("/files/{file_path:path}")
def read_ultron_file(
    file_path: str,
    raw: bool = Query(default=False, description="Return raw file text instead of a JSON envelope."),
):
    """Read any config or text file inside ``~/.ultron``."""
    path, rel_path = _resolve_ultron_file(file_path)
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail=f"File {rel_path!r} not found")

    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=415, detail=f"File {rel_path!r} is not UTF-8 text"
        ) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not read {rel_path!r}: {exc}") from exc

    if raw:
        media_type = "application/json" if path.suffix.lower() == ".json" else "text/plain; charset=utf-8"
        return Response(content=text, media_type=media_type)

    if path.suffix.lower() == ".json":
        try:
            return {
                "path": rel_path,
                "format": "json",
                "content": json.loads(text),
            }
        except json.JSONDecodeError as exc:
            return {
                "path": rel_path,
                "format": "text",
                "content": text,
                "json_error": str(exc),
            }

    return {
        "path": rel_path,
        "format": "text",
        "content": text,
    }


@router.put("/files/{file_path:path}")
def write_ultron_file(file_path: str, payload: ConfigFileWriteRequest) -> dict[str, Any]:
    """Create or overwrite a config or text file inside ``~/.ultron``."""
    path, rel_path = _resolve_ultron_file(file_path)
    if path.exists() and path.is_dir():
        raise HTTPException(status_code=400, detail=f"{rel_path!r} is a directory")

    content = payload.content
    if path.suffix.lower() == ".json":
        if isinstance(content, str):
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid JSON content for {rel_path!r}: {exc}",
                ) from exc
            _write_json(path, parsed)
        else:
            _write_json(path, content)
    else:
        if isinstance(content, str):
            _atomic_write_text(path, content)
        else:
            _write_json(path, content)

    return {
        "path": rel_path,
        "status": "saved",
        "size_bytes": path.stat().st_size,
    }


@router.patch("/files/{file_path:path}")
def patch_ultron_json_file(file_path: str, updates: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge a JSON object into a ``.json`` config file inside ``~/.ultron``."""
    path, rel_path = _resolve_ultron_file(file_path)
    if path.suffix.lower() != ".json":
        raise HTTPException(
            status_code=400,
            detail="PATCH is only supported for .json files; use PUT for other files",
        )

    existing = _read_json(path, default={})
    if not isinstance(existing, dict):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot PATCH {rel_path!r} because its root value is not a JSON object",
        )

    _deep_merge(existing, updates)
    _write_json(path, existing)
    return {
        "path": rel_path,
        "status": "updated",
        "content": existing,
    }


@router.delete("/files/{file_path:path}")
def delete_ultron_file(file_path: str) -> dict[str, Any]:
    """Delete a file inside ``~/.ultron``."""
    path, rel_path = _resolve_ultron_file(file_path)
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail=f"File {rel_path!r} not found")
    path.unlink()
    return {"path": rel_path, "status": "deleted"}
