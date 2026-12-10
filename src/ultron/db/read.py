from sqlalchemy import func, select

from .connection import SessionLocal
from .models import ApplicationDB, JobDB


def _to_dict(record):
    return {
        column.name: getattr(record, column.name)
        for column in record.__table__.columns
    }


def get_job_by_id(job_id: int) -> dict | None:
    with SessionLocal() as session:
        job = session.get(JobDB, job_id)
        return _to_dict(job) if job is not None else None


def get_job_by_url(job_url: str) -> dict | None:
    with SessionLocal() as session:
        job = session.scalar(select(JobDB).where(JobDB.job_url == job_url))
        return _to_dict(job) if job is not None else None


def get_jobs(
    status: str | None = None,
    company: str | None = None,
    limit: int = 100,
    offset: int = 0
) -> list[dict]:
    query = select(JobDB)
    if status is not None:
        query = query.where(JobDB.status == status)
    if company is not None:
        query = query.where(JobDB.company == company)
    query = query.order_by(JobDB.id).limit(limit).offset(offset)

    with SessionLocal() as session:
        return [_to_dict(job) for job in session.scalars(query)]


def get_application_by_id(application_id: int) -> dict | None:
    with SessionLocal() as session:
        application = session.get(ApplicationDB, application_id)
        return _to_dict(application) if application is not None else None


def get_applications(
    status: str | None = None,
    job_id: int | None = None,
    limit: int = 100,
    offset: int = 0
) -> list[dict]:
    query = select(ApplicationDB)
    if status is not None:
        query = query.where(ApplicationDB.status == status)
    if job_id is not None:
        query = query.where(ApplicationDB.job_id == job_id)
    query = query.order_by(ApplicationDB.id).limit(limit).offset(offset)

    with SessionLocal() as session:
        return [_to_dict(application) for application in session.scalars(query)]


def get_applications_for_job(
    job_id: int,
    limit: int = 100,
    offset: int = 0
) -> list[dict]:
    return get_applications(job_id=job_id, limit=limit, offset=offset)


def count_jobs() -> int:
    with SessionLocal() as session:
        return int(session.scalar(select(func.count()).select_from(JobDB)) or 0)


def count_applications() -> int:
    with SessionLocal() as session:
        return int(
            session.scalar(select(func.count()).select_from(ApplicationDB)) or 0
        )