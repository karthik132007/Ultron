from datetime import date, datetime, time, timezone

from sqlalchemy import asc, desc, func, or_, select

from .connection import SessionLocal
from .models import ApplicationDB, JobDB

_JOB_SORT_COLUMNS = {
    "id": JobDB.id,
    "title": JobDB.title,
    "company": JobDB.company,
    "location": JobDB.location,
    "job_source": JobDB.job_source,
    "status": JobDB.status,
    "created_at": JobDB.created_at,
    "updated_at": JobDB.updated_at,
}

_APPLICATION_SORT_COLUMNS = {
    "id": ApplicationDB.id,
    "job_id": ApplicationDB.job_id,
    "status": ApplicationDB.status,
    "resume_modified": ApplicationDB.resume_modified,
    "created_at": ApplicationDB.created_at,
    "updated_at": ApplicationDB.updated_at,
}


def _to_dict(record):
    return {
        column.name: getattr(record, column.name)
        for column in record.__table__.columns
    }


def _parse_datetime_bound(value: datetime | date | str | None, *, end_of_day: bool = False) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.max if end_of_day else time.min)

    text = value.strip()
    if not text:
        return None

    # Date-only strings like YYYY-MM-DD expand to start/end of that day.
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            parsed_date = date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"Invalid date filter {value!r}") from exc
        return datetime.combine(parsed_date, time.max if end_of_day else time.min)

    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed_dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"Invalid datetime filter {value!r}") from exc

    if parsed_dt.tzinfo is not None:
        return parsed_dt.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed_dt


def _split_csv_filter(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def _apply_job_filters(
    query,
    *,
    status: str | None = None,
    company: str | None = None,
    job_source: str | None = None,
    location: str | None = None,
    search: str | None = None,
    created_from: datetime | date | str | None = None,
    created_to: datetime | date | str | None = None,
    updated_from: datetime | date | str | None = None,
    updated_to: datetime | date | str | None = None,
):
    statuses = _split_csv_filter(status)
    if len(statuses) == 1:
        query = query.where(func.lower(JobDB.status) == statuses[0].lower())
    elif len(statuses) > 1:
        query = query.where(func.lower(JobDB.status).in_([s.lower() for s in statuses]))

    if company is not None and company.strip():
        query = query.where(JobDB.company.ilike(f"%{company.strip()}%"))

    sources = _split_csv_filter(job_source)
    if len(sources) == 1:
        query = query.where(func.lower(JobDB.job_source) == sources[0].lower())
    elif len(sources) > 1:
        query = query.where(func.lower(JobDB.job_source).in_([s.lower() for s in sources]))

    if location is not None and location.strip():
        query = query.where(JobDB.location.ilike(f"%{location.strip()}%"))

    if search is not None and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(
                JobDB.title.ilike(pattern),
                JobDB.company.ilike(pattern),
                JobDB.location.ilike(pattern),
                JobDB.job_description.ilike(pattern),
                JobDB.job_source.ilike(pattern),
                JobDB.job_url.ilike(pattern),
            )
        )

    created_start = _parse_datetime_bound(created_from, end_of_day=False)
    created_end = _parse_datetime_bound(created_to, end_of_day=True)
    updated_start = _parse_datetime_bound(updated_from, end_of_day=False)
    updated_end = _parse_datetime_bound(updated_to, end_of_day=True)

    if created_start is not None:
        query = query.where(JobDB.created_at >= created_start)
    if created_end is not None:
        query = query.where(JobDB.created_at <= created_end)
    if updated_start is not None:
        query = query.where(JobDB.updated_at >= updated_start)
    if updated_end is not None:
        query = query.where(JobDB.updated_at <= updated_end)

    return query


def _apply_application_filters(
    query,
    *,
    status: str | None = None,
    job_id: int | None = None,
    resume_modified: bool | None = None,
    search: str | None = None,
    created_from: datetime | date | str | None = None,
    created_to: datetime | date | str | None = None,
    updated_from: datetime | date | str | None = None,
    updated_to: datetime | date | str | None = None,
):
    statuses = _split_csv_filter(status)
    if len(statuses) == 1:
        query = query.where(func.lower(ApplicationDB.status) == statuses[0].lower())
    elif len(statuses) > 1:
        query = query.where(func.lower(ApplicationDB.status).in_([s.lower() for s in statuses]))

    if job_id is not None:
        query = query.where(ApplicationDB.job_id == job_id)
    if resume_modified is not None:
        query = query.where(ApplicationDB.resume_modified.is_(resume_modified))

    if search is not None and search.strip():
        pattern = f"%{search.strip()}%"
        matching_jobs = select(JobDB.id).where(
            or_(
                JobDB.title.ilike(pattern),
                JobDB.company.ilike(pattern),
                JobDB.location.ilike(pattern),
                JobDB.job_source.ilike(pattern),
            )
        )
        query = query.where(
            or_(
                ApplicationDB.status.ilike(pattern),
                ApplicationDB.summary_of_resume_change.ilike(pattern),
                ApplicationDB.job_id.in_(matching_jobs),
            )
        )

    created_start = _parse_datetime_bound(created_from, end_of_day=False)
    created_end = _parse_datetime_bound(created_to, end_of_day=True)
    updated_start = _parse_datetime_bound(updated_from, end_of_day=False)
    updated_end = _parse_datetime_bound(updated_to, end_of_day=True)

    if created_start is not None:
        query = query.where(ApplicationDB.created_at >= created_start)
    if created_end is not None:
        query = query.where(ApplicationDB.created_at <= created_end)
    if updated_start is not None:
        query = query.where(ApplicationDB.updated_at >= updated_start)
    if updated_end is not None:
        query = query.where(ApplicationDB.updated_at <= updated_end)

    return query


def _resolve_sort(columns: dict, sort_by: str, sort_order: str):
    column = columns.get(sort_by)
    if column is None:
        valid = ", ".join(sorted(columns))
        raise ValueError(f"Unsupported sort_by {sort_by!r}; expected one of: {valid}")
    normalized_order = (sort_order or "asc").strip().lower()
    if normalized_order not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort_order {sort_order!r}; expected 'asc' or 'desc'")
    return asc(column) if normalized_order == "asc" else desc(column)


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
    offset: int = 0,
    *,
    job_source: str | None = None,
    location: str | None = None,
    search: str | None = None,
    created_from: datetime | date | str | None = None,
    created_to: datetime | date | str | None = None,
    updated_from: datetime | date | str | None = None,
    updated_to: datetime | date | str | None = None,
    sort_by: str = "id",
    sort_order: str = "asc",
) -> list[dict]:
    query = _apply_job_filters(
        select(JobDB),
        status=status,
        company=company,
        job_source=job_source,
        location=location,
        search=search,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
    )
    order_clause = _resolve_sort(_JOB_SORT_COLUMNS, sort_by, sort_order)
    query = query.order_by(order_clause, JobDB.id).limit(limit).offset(offset)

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
    offset: int = 0,
    *,
    resume_modified: bool | None = None,
    search: str | None = None,
    created_from: datetime | date | str | None = None,
    created_to: datetime | date | str | None = None,
    updated_from: datetime | date | str | None = None,
    updated_to: datetime | date | str | None = None,
    sort_by: str = "id",
    sort_order: str = "asc",
) -> list[dict]:
    query = _apply_application_filters(
        select(ApplicationDB),
        status=status,
        job_id=job_id,
        resume_modified=resume_modified,
        search=search,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
    )
    order_clause = _resolve_sort(_APPLICATION_SORT_COLUMNS, sort_by, sort_order)
    query = query.order_by(order_clause, ApplicationDB.id).limit(limit).offset(offset)

    with SessionLocal() as session:
        return [_to_dict(application) for application in session.scalars(query)]


def get_applications_for_job(
    job_id: int,
    limit: int = 100,
    offset: int = 0
) -> list[dict]:
    return get_applications(job_id=job_id, limit=limit, offset=offset)


def count_jobs(
    status: str | None = None,
    company: str | None = None,
    *,
    job_source: str | None = None,
    location: str | None = None,
    search: str | None = None,
    created_from: datetime | date | str | None = None,
    created_to: datetime | date | str | None = None,
    updated_from: datetime | date | str | None = None,
    updated_to: datetime | date | str | None = None,
) -> int:
    query = _apply_job_filters(
        select(func.count()).select_from(JobDB),
        status=status,
        company=company,
        job_source=job_source,
        location=location,
        search=search,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
    )
    with SessionLocal() as session:
        return int(session.scalar(query) or 0)


def count_applications(
    status: str | None = None,
    job_id: int | None = None,
    *,
    resume_modified: bool | None = None,
    search: str | None = None,
    created_from: datetime | date | str | None = None,
    created_to: datetime | date | str | None = None,
    updated_from: datetime | date | str | None = None,
    updated_to: datetime | date | str | None = None,
) -> int:
    query = _apply_application_filters(
        select(func.count()).select_from(ApplicationDB),
        status=status,
        job_id=job_id,
        resume_modified=resume_modified,
        search=search,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
    )
    with SessionLocal() as session:
        return int(session.scalar(query) or 0)