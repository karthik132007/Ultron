"""Job database read/write endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.exc import IntegrityError

from ultron.backend.models import Job
from ultron.db import create as db_create
from ultron.db import delete as db_delete
from ultron.db import read as db_read
from ultron.db import update as db_update

from .schemas import JobCreate, JobUpdate
from .serializers import serialize

router = APIRouter(prefix="/jobs", tags=["database/jobs"])


def _require_job(job_id: int) -> dict:
    job = db_read.get_job_by_id(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return job


@router.get("")
def list_jobs(
    status: str | None = None,
    company: str | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """List jobs with optional status/company filters."""
    return serialize(
        db_read.get_jobs(
            status=status, company=company, limit=limit, offset=offset
        )
    )


@router.get("/by-url")
def get_job_by_url_endpoint(url: str = Query(..., min_length=1)) -> dict:
    """Look a job up by its exact URL."""
    job = db_read.get_job_by_url(url)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job with URL {url!r} not found")
    return serialize(job)


@router.post("")
def create_job(payload: JobCreate) -> dict:
    """Create a job row. A duplicate ``job_url`` returns 409."""
    if db_read.get_job_by_url(payload.job_url) is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A job with URL {payload.job_url!r} already exists",
        )

    job = Job(
        title=payload.title,
        company=payload.company or "",
        job_description=payload.job_description or "",
        location=payload.location or "",
        job_url=payload.job_url,
        job_source=payload.job_source or "",
        status=payload.status,
        created_at="",
        updated_at="",
    )
    try:
        message = db_create.add_job_to_db(job)
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="A job with this URL already exists"
        ) from exc
    return {
        "message": message,
        "job": serialize(db_read.get_job_by_url(payload.job_url)),
    }


@router.get("/{job_id}/applications")
def list_job_applications(
    job_id: int,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """List applications belonging to one job."""
    _require_job(job_id)
    return serialize(
        db_read.get_applications_for_job(job_id, limit=limit, offset=offset)
    )


@router.get("/{job_id}")
def get_job(job_id: int) -> dict:
    """Read one job by its numeric ID."""
    return serialize(_require_job(job_id))


@router.patch("/{job_id}")
def patch_job(job_id: int, payload: JobUpdate) -> dict:
    """Update only the supplied job fields."""
    existing = _require_job(job_id)
    fields = payload.model_dump(exclude_unset=True)
    if not fields:
        return {"message": "No fields supplied; nothing changed", "job": serialize(existing)}

    new_url = fields.get("job_url")
    if new_url and new_url != existing.get("job_url"):
        duplicate = db_read.get_job_by_url(new_url)
        if duplicate is not None and duplicate["id"] != job_id:
            raise HTTPException(
                status_code=409,
                detail=f"Another job already uses URL {new_url!r}",
            )

    try:
        message = db_update.update_job(job_id, **fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(
            status_code=400, detail="The supplied values violate a database constraint"
        ) from exc
    return {"message": message, "job": serialize(db_read.get_job_by_id(job_id))}


@router.delete("/{job_id}")
def remove_job(job_id: int) -> dict:
    """Delete a job and its applications."""
    _require_job(job_id)
    return {"message": db_delete.delete_job(job_id), "job_id": job_id}
