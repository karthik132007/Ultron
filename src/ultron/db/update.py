from sqlalchemy.sql import func

from .connection import SessionLocal
from .models import ApplicationDB, JobDB


_PROTECTED_FIELDS = {"id", "created_at", "updated_at"}


def _update_record(model, record_id: int, entity_name: str, **fields) -> str:
    column_names = {column.key for column in model.__table__.columns}
    invalid_fields = set(fields) - column_names | (set(fields) & _PROTECTED_FIELDS)
    if invalid_fields:
        names = ", ".join(sorted(invalid_fields))
        raise ValueError(f"Cannot update {entity_name} fields: {names}")

    with SessionLocal() as session:
        record = session.get(model, record_id)
        if record is None:
            return f"{entity_name} {record_id} not found in DataBase"

        for field, value in fields.items():
            setattr(record, field, value)
        record.updated_at = func.current_timestamp()
        session.commit()
        return f"{entity_name} {record_id} updated in DataBase"


def update_job(job_id: int, **fields) -> str:
    return _update_record(JobDB, job_id, "Job", **fields)


def update_job_status(job_id: int, status: str) -> str:
    return update_job(job_id, status=status)


def update_application(application_id: int, **fields) -> str:
    return _update_record(ApplicationDB, application_id, "Application", **fields)


def update_application_status(application_id: int, status: str) -> str:
    return update_application(application_id, status=status)