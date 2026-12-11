"""Resume upload endpoint."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile

from ultron.config import get_ultron_home

router = APIRouter(prefix="/resumes", tags=["resumes"])

_ULTRON_HOME = get_ultron_home()
_SUPPORTED_SUFFIXES = {".pdf", ".md", ".txt", ".tex"}
_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_CHUNK_SIZE = 64 * 1024


@router.post("/upload")
async def upload_resume(file: UploadFile = File(...)) -> dict[str, str | int]:
    """Save a resume under ``~/.ultron/data/resumes/original``."""
    filename = PurePosixPath((file.filename or "").replace("\\", "/")).name
    if filename in {"", ".", ".."} or "\x00" in filename:
        raise HTTPException(status_code=400, detail="A valid resume filename is required")
    if Path(filename).suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported resume type; allowed extensions: {', '.join(sorted(_SUPPORTED_SUFFIXES))}",
        )

    root = _ULTRON_HOME.resolve()
    directory = (root / "data" / "resumes" / "original").resolve()
    if not directory.is_relative_to(root):
        raise HTTPException(status_code=403, detail="Resume directory escapes ~/.ultron")
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not create resume directory: {exc}") from exc

    destination = directory / filename
    temporary = directory / f".{uuid4().hex}.upload"
    size_bytes = 0
    try:
        with temporary.open("xb") as output:
            while chunk := await file.read(_CHUNK_SIZE):
                size_bytes += len(chunk)
                if size_bytes > _MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Resume upload exceeds the 25 MiB limit")
                output.write(chunk)
        if size_bytes == 0:
            raise HTTPException(status_code=400, detail="Resume file cannot be empty")

        try:
            os.link(temporary, destination)
        except FileExistsError as exc:
            raise HTTPException(
                status_code=409,
                detail=f"A resume named {filename!r} already exists",
            ) from exc
    except HTTPException:
        raise
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not save resume: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)
        await file.close()

    return {
        "file_name": filename,
        "path": str(destination),
        "size_bytes": size_bytes,
        "status": "uploaded",
    }
