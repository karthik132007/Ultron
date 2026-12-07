from ultron.backend.models import Job, Application
from .connection import SessionLocal
from .models import JobDB


def add_job_to_db(job: Job):
    with SessionLocal() as session:
        db_job = JobDB(**job.model_dump(
            exclude={"created_at", "updated_at"}
        ))

        session.add(db_job)
        session.commit()
        session.refresh(db_job)

        return db_job.id