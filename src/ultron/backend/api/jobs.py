"""Job database read/write endpoints."""

from __future__ import annotations

import csv
import io
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy.exc import IntegrityError

from ultron.backend.models import Job
from ultron.db import create as db_create
from ultron.db import delete as db_delete
from ultron.db import read as db_read
from ultron.db import update as db_update

from .schemas import JobCreate, JobUpdate
from .serializers import serialize

router = APIRouter(prefix="/jobs", tags=["database/jobs"])

_JOB_CSV_COLUMNS = [
    "id",
    "title",
    "company",
    "location",
    "job_source",
    "status",
    "job_url",
    "job_description",
    "created_at",
    "updated_at",
]


def _require_job(job_id: int) -> dict:
    job = db_read.get_job_by_id(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return job


@router.get("")
def list_jobs(
    status: str | None = None,
    company: str | None = None,
    job_source: str | None = None,
    location: str | None = None,
    q: str | None = Query(default=None, description="Search title, company, location, source, URL, or description."),
    created_from: str | None = Query(default=None, description="Filter created_at >= ISO date or datetime."),
    created_to: str | None = Query(default=None, description="Filter created_at <= ISO date or datetime."),
    updated_from: str | None = Query(default=None, description="Filter updated_at >= ISO date or datetime."),
    updated_to: str | None = Query(default=None, description="Filter updated_at <= ISO date or datetime."),
    sort_by: Literal["id", "title", "company", "location", "job_source", "status", "created_at", "updated_at"] = "id",
    sort_order: Literal["asc", "desc"] = "asc",
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """List jobs with optional status, company, source, location, search, date-range, and sort options."""
    try:
        rows = db_read.get_jobs(
            status=status,
            company=company,
            job_source=job_source,
            location=location,
            search=q,
            created_from=created_from,
            created_to=created_to,
            updated_from=updated_from,
            updated_to=updated_to,
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return serialize(rows)


@router.get("/count")
def count_filtered_jobs(
    status: str | None = None,
    company: str | None = None,
    job_source: str | None = None,
    location: str | None = None,
    q: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    updated_from: str | None = None,
    updated_to: str | None = None,
) -> dict[str, int]:
    """Return total count of jobs matching the given filters."""
    try:
        total = db_read.count_jobs(
            status=status,
            company=company,
            job_source=job_source,
            location=location,
            search=q,
            created_from=created_from,
            created_to=created_to,
            updated_from=updated_from,
            updated_to=updated_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"count": total}


@router.get("/export")
def export_jobs_csv(
    status: str | None = None,
    company: str | None = None,
    job_source: str | None = None,
    location: str | None = None,
    q: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    updated_from: str | None = None,
    updated_to: str | None = None,
    sort_by: Literal["id", "title", "company", "location", "job_source", "status", "created_at", "updated_at"] = "id",
    sort_order: Literal["asc", "desc"] = "asc",
    limit: int = Query(default=10000, ge=1, le=50000),
    offset: int = Query(default=0, ge=0),
) -> Response:
    """Export filtered jobs as downloadable CSV."""
    try:
        rows = serialize(
            db_read.get_jobs(
                status=status,
                company=company,
                job_source=job_source,
                location=location,
                search=q,
                created_from=created_from,
                created_to=created_to,
                updated_from=updated_from,
                updated_to=updated_to,
                sort_by=sort_by,
                sort_order=sort_order,
                limit=limit,
                offset=offset,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(_JOB_CSV_COLUMNS)
    for row in rows:
        writer.writerow([row.get(col, "") if row.get(col) is not None else "" for col in _JOB_CSV_COLUMNS])

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ultron_jobs.csv"'},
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
