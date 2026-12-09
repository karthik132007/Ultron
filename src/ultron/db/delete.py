from .connection import SessionLocal
from .models import ApplicationDB, JobDB


def _delete_record(model, record_id: int, entity_name: str) -> str:
    with SessionLocal() as session:
        record = session.get(model, record_id)
        if record is None:
            return f"{entity_name} {record_id} not found in DataBase"

        session.delete(record)
        session.commit()
        return f"{entity_name} {record_id} deleted from DataBase"


def delete_job(job_id: int) -> str:
    return _delete_record(JobDB, job_id, "Job")


def delete_application(application_id: int) -> str:
    return _delete_record(ApplicationDB, application_id, "Application")