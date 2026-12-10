"""Application database read/write endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.exc import IntegrityError

from ultron.backend.models import Application
from ultron.db import create as db_create
from ultron.db import delete as db_delete
from ultron.db import read as db_read
from ultron.db import update as db_update

from .schemas import ApplicationCreate, ApplicationUpdate
from .serializers import serialize

router = APIRouter(prefix="/applications", tags=["database/applications"])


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
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """List applications with optional status/job filters."""
    return serialize(
        db_read.get_applications(
            status=status, job_id=job_id, limit=limit, offset=offset
        )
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
