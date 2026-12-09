from datetime import datetime

from langchain.tools import tool

from ultron.backend.models import Application, Job
from ultron.db.create import add_application_to_db, add_job_to_db
from ultron.db.delete import delete_application, delete_job
from ultron.db.read import (
    get_application_by_id,
    get_applications,
    get_job_by_id,
    get_job_by_url,
    get_jobs,
)
from ultron.db.update import update_application, update_job


def _serialize(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    return value


@tool("save_job_to_db", description="Save a job listing to the database")
def save_job_to_db(
    title: str,
    company: str,
    job_description: str,
    location: str,
    job_url: str,
    job_source: str,
    status: str = "discovered"
) -> str:
    """Save a job unless its URL is already present."""
    if get_job_by_url(job_url) is not None:
        return f"Job with URL {job_url} already exists in DataBase"

    job = Job(
        title=title,
        company=company,
        job_description=job_description,
        location=location,
        job_url=job_url,
        job_source=job_source,
        status=status,
        created_at="",
        updated_at=""
    )
    return add_job_to_db(job)


@tool("save_application_to_db", description="Save an application for an existing job")
def save_application_to_db(
    job_id: int,
    status: str = "Applied",
    resume_modified: bool = False,
    summary_of_resume_change: str = ""
) -> str:
    """Save an application, requiring its job to exist."""
    if get_job_by_id(job_id) is None:
        return f"Job {job_id} not found in DataBase"

    application = Application(
        job_id=job_id,
        status=status,
        resume_modified=resume_modified,
        summary_of_resume_change=summary_of_resume_change,
        created_at="",
        updated_at=""
    )
    return add_application_to_db(application)


@tool("get_job_from_db", description="Get a job from the database by its ID")
def get_job_from_db(job_id: int) -> dict | str:
    """Return a job record or a not-found message."""
    job = get_job_by_id(job_id)
    return _serialize(job) if job is not None else f"Job {job_id} not found in DataBase"


@tool("get_job_by_url_from_db", description="Get a job from the database by its URL")
def get_job_by_url_from_db(job_url: str) -> dict | str:
    """Return a job record or a not-found message."""
    job = get_job_by_url(job_url)
    return _serialize(job) if job is not None else f"Job with URL {job_url} not found in DataBase"


@tool("list_jobs_from_db", description="List jobs in the database with optional filters")
def list_jobs_from_db(
    status: str | None = None,
    company: str | None = None,
    limit: int = 100,
    offset: int = 0
) -> list[dict]:
    """List jobs, optionally filtered by status and company."""
    return _serialize(get_jobs(status=status, company=company, limit=limit, offset=offset))


@tool("get_application_from_db", description="Get an application from the database by its ID")
def get_application_from_db(application_id: int) -> dict | str:
    """Return an application record or a not-found message."""
    application = get_application_by_id(application_id)
    return (
        _serialize(application)
        if application is not None
        else f"Application {application_id} not found in DataBase"
    )


@tool("list_applications_from_db", description="List applications with optional status and job filters")
def list_applications_from_db(
    status: str | None = None,
    job_id: int | None = None,
    limit: int = 100,
    offset: int = 0
) -> list[dict]:
    """List applications, optionally filtered by status and job ID."""
    return _serialize(get_applications(status=status, job_id=job_id, limit=limit, offset=offset))


@tool("update_job_in_db", description="Update fields on a job in the database")
def update_job_in_db(
    job_id: int,
    title: str | None = None,
    company: str | None = None,
    job_description: str | None = None,
    location: str | None = None,
    job_url: str | None = None,
    job_source: str | None = None,
    status: str | None = None
) -> str:
    """Update only the job fields supplied with non-null values."""
    fields = {
        key: value
        for key, value in {
            "title": title,
            "company": company,
            "job_description": job_description,
            "location": location,
            "job_url": job_url,
            "job_source": job_source,
            "status": status
        }.items()
        if value is not None
    }
    if not fields:
        return f"Job {job_id} update skipped: no fields provided"
    return update_job(job_id, **fields)


@tool("update_application_in_db", description="Update fields on an application in the database")
def update_application_in_db(
    application_id: int,
    job_id: int | None = None,
    status: str | None = None,
    resume_modified: bool | None = None,
    summary_of_resume_change: str | None = None
) -> str:
    """Update only the application fields supplied with non-null values."""
    fields = {
        key: value
        for key, value in {
            "job_id": job_id,
            "status": status,
            "resume_modified": resume_modified,
            "summary_of_resume_change": summary_of_resume_change
        }.items()
        if value is not None
    }
    if not fields:
        return f"Application {application_id} update skipped: no fields provided"
    return update_application(application_id, **fields)


@tool("delete_job_from_db", description="Delete a job from the database")
def delete_job_from_db(job_id: int) -> str:
    """Delete a job and its associated applications."""
    return delete_job(job_id)


@tool("delete_application_from_db", description="Delete an application from the database")
def delete_application_from_db(application_id: int) -> str:
    """Delete an application from the database."""
    return delete_application(application_id)


db_tools = [
    save_job_to_db,
    save_application_to_db,
    get_job_from_db,
    get_job_by_url_from_db,
    list_jobs_from_db,
    get_application_from_db,
    list_applications_from_db,
    update_job_in_db,
    update_application_in_db,
    delete_job_from_db,
    delete_application_from_db
]

db_read_tools = [
    get_job_from_db,
    get_job_by_url_from_db,
    list_jobs_from_db,
    get_application_from_db,
    list_applications_from_db,
]
