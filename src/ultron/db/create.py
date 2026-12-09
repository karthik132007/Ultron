from ultron.backend.models import Job, Application
from .connection import SessionLocal
from .models import JobDB, ApplicationDB


def add_job_to_db(job: Job):
    with SessionLocal() as session:
        db_job = JobDB(**job.model_dump(
            exclude={"created_at", "updated_at"}
        ))

        session.add(db_job)
        session.commit()
        session.refresh(db_job)

        return f"Job {db_job.id} added to DataBase"

def add_application_to_db(application: Application):
    with SessionLocal() as session:
        db_application = ApplicationDB(**application.model_dump(
            exclude={"created_at", "updated_at"}
        ))

        session.add(db_application)
        session.commit()
        session.refresh(db_application)

        return f"Application {db_application.id} added to DataBase"

