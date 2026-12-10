"""Application database read/write endpoints."""

from __future__ import annotations

import csv
import io
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy.exc import IntegrityError

from ultron.backend.models import Application
from ultron.db import create as db_create
from ultron.db import delete as db_delete
from ultron.db import read as db_read
from ultron.db import update as db_update

from .schemas import ApplicationCreate, ApplicationUpdate
from .serializers import serialize

router = APIRouter(prefix="/applications", tags=["database/applications"])

_APPLICATION_CSV_COLUMNS = [
    "id",
    "job_id",
    "status",
    "resume_modified",
    "summary_of_resume_change",
    "created_at",
    "updated_at",
]


def _require_application(application_id: int) -> dict:
    application = db_read.get_application_by_id(application_id)
    if application is None:
        raise HTTPException(
            status_code=404, detail=f"Application {application_id} not found"
        )
    return application


def _require_job(job_id: int) -> None:
    if db_read.get_job_by_id(job_id) is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")


@router.get("")
def list_applications(
    status: str | None = None,
    job_id: int | None = Query(default=None, ge=1),
    resume_modified: bool | None = None,
    q: str | None = Query(default=None, description="Search status, resume change summary, or linked job fields."),
    created_from: str | None = Query(default=None, description="Filter created_at >= ISO date or datetime."),
    created_to: str | None = Query(default=None, description="Filter created_at <= ISO date or datetime."),
    updated_from: str | None = Query(default=None, description="Filter updated_at >= ISO date or datetime."),
    updated_to: str | None = Query(default=None, description="Filter updated_at <= ISO date or datetime."),
    sort_by: Literal["id", "job_id", "status", "resume_modified", "created_at", "updated_at"] = "id",
    sort_order: Literal["asc", "desc"] = "asc",
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """List applications with optional status, job_id, resume_modified, search, date-range, and sort options."""
    try:
        rows = db_read.get_applications(
            status=status,
            job_id=job_id,
            resume_modified=resume_modified,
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
def count_filtered_applications(
    status: str | None = None,
    job_id: int | None = Query(default=None, ge=1),
    resume_modified: bool | None = None,
    q: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    updated_from: str | None = None,
    updated_to: str | None = None,
) -> dict[str, int]:
    """Return total count of applications matching the given filters."""
    try:
        total = db_read.count_applications(
            status=status,
            job_id=job_id,
            resume_modified=resume_modified,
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
def export_applications_csv(
    status: str | None = None,
    job_id: int | None = Query(default=None, ge=1),
    resume_modified: bool | None = None,
    q: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    updated_from: str | None = None,
    updated_to: str | None = None,
    sort_by: Literal["id", "job_id", "status", "resume_modified", "created_at", "updated_at"] = "id",
    sort_order: Literal["asc", "desc"] = "asc",
    limit: int = Query(default=10000, ge=1, le=50000),
    offset: int = Query(default=0, ge=0),
) -> Response:
    """Export filtered applications as downloadable CSV."""
    try:
        rows = serialize(
            db_read.get_applications(
                status=status,
                job_id=job_id,
                resume_modified=resume_modified,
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
    writer.writerow(_APPLICATION_CSV_COLUMNS)
    for row in rows:
        writer.writerow([row.get(col, "") if row.get(col) is not None else "" for col in _APPLICATION_CSV_COLUMNS])

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ultron_applications.csv"'},
    )


@router.post("")
def create_application(payload: ApplicationCreate) -> dict:
    """Create an application for an existing job."""
    _require_job(payload.job_id)
    application = Application(
        job_id=payload.job_id,
        status=payload.status,
        resume_modified=payload.resume_modified,
        summary_of_resume_change=payload.summary_of_resume_change or "",
        created_at="",
        updated_at="",
    )
    message = db_create.add_application_to_db(application)
    record = db_read.get_applications(
        job_id=payload.job_id, limit=1000, offset=0
    )[-1]
    return {"message": message, "application": serialize(record)}


@router.get("/{application_id}")
def get_application(application_id: int) -> dict:
    """Read one application by ID."""
    return serialize(_require_application(application_id))


@router.patch("/{application_id}")
def patch_application(application_id: int, payload: ApplicationUpdate) -> dict:
    """Update only the supplied application fields."""
    existing = _require_application(application_id)
    fields = payload.model_dump(exclude_unset=True)
    if not fields:
        return {
            "message": "No fields supplied; nothing changed",
            "application": serialize(existing),
        }
    if "job_id" in fields:
        if fields["job_id"] is None:
            raise HTTPException(status_code=400, detail="job_id cannot be null")
        _require_job(fields["job_id"])

    try:
        message = db_update.update_application(application_id, **fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(
            status_code=400, detail="The supplied values violate a database constraint"
        ) from exc
    return {
        "message": message,
        "application": serialize(db_read.get_application_by_id(application_id)),
    }


@router.delete("/{application_id}")
def remove_application(application_id: int) -> dict:
    """Delete one application."""
    _require_application(application_id)
    return {
        "message": db_delete.delete_application(application_id),
        "application_id": application_id,
    }
