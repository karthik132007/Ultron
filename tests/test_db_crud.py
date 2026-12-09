import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ultron.backend.models import Application, Job
from ultron.db import connection, create, delete, read, update


@pytest.fixture
def db(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool
    )
    connection.Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine)
    for module in (create, read, update, delete):
        monkeypatch.setattr(module, "SessionLocal", session_local)

    yield

    connection.Base.metadata.drop_all(engine)
    engine.dispose()


def make_job(**overrides):
    values = {
        "title": "Software Engineer",
        "company": "Example Corp",
        "job_description": "Build software",
        "location": "Remote",
        "job_url": "https://example.test/jobs/1",
        "job_source": "Example",
        "status": "discovered",
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00"
    }
    values.update(overrides)
    return Job(**values)


def make_application(job_id: int, **overrides):
    values = {
        "job_id": job_id,
        "status": "Applied",
        "resume_modified": False,
        "summary_of_resume_change": "",
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00"
    }
    values.update(overrides)
    return Application(**values)


def test_job_and_application_crud_flow(db):
    assert create.add_job_to_db(make_job()) == "Job 1 added to DataBase"
    job = read.get_job_by_url("https://example.test/jobs/1")
    assert job["id"] == 1
    assert read.get_job_by_id(1) == job
    assert read.get_jobs(status="discovered", company="Example Corp") == [job]
    assert read.get_jobs(limit=1, offset=1) == []

    assert create.add_application_to_db(make_application(1)) == "Application 1 added to DataBase"
    application = read.get_application_by_id(1)
    assert application["job_id"] == 1
    assert read.get_applications(status="Applied", job_id=1) == [application]
    assert read.get_applications_for_job(1) == [application]

    assert update.update_job(1, company="Updated Corp") == "Job 1 updated in DataBase"
    assert update.update_job_status(1, "saved") == "Job 1 updated in DataBase"
    updated_job = read.get_job_by_id(1)
    assert updated_job["company"] == "Updated Corp"
    assert updated_job["status"] == "saved"
    assert updated_job["updated_at"] is not None

    assert update.update_application(1, resume_modified=True) == "Application 1 updated in DataBase"
    assert update.update_application_status(1, "interview") == "Application 1 updated in DataBase"
    updated_application = read.get_application_by_id(1)
    assert updated_application["resume_modified"] is True
    assert updated_application["status"] == "interview"
    assert updated_application["updated_at"] is not None

    assert delete.delete_application(1) == "Application 1 deleted from DataBase"
    assert read.get_application_by_id(1) is None
    assert read.get_applications_for_job(1) == []
    assert delete.delete_job(1) == "Job 1 deleted from DataBase"
    assert read.get_job_by_id(1) is None


def test_delete_job_cascades_to_applications(db):
    create.add_job_to_db(make_job())
    create.add_application_to_db(make_application(1))
    create.add_application_to_db(make_application(1, status="In Progress"))

    assert delete.delete_job(1) == "Job 1 deleted from DataBase"
    assert read.get_applications_for_job(1) == []


def test_missing_records_return_empty_or_not_found_messages(db):
    assert read.get_job_by_id(404) is None
    assert read.get_job_by_url("https://example.test/missing") is None
    assert read.get_jobs() == []
    assert read.get_application_by_id(404) is None
    assert read.get_applications() == []
    assert update.update_job(404, status="saved") == "Job 404 not found in DataBase"
    assert update.update_application(404, status="Applied") == "Application 404 not found in DataBase"
    assert delete.delete_job(404) == "Job 404 not found in DataBase"
    assert delete.delete_application(404) == "Application 404 not found in DataBase"


@pytest.mark.parametrize("field", ["id", "created_at", "updated_at", "unknown"])
def test_updates_reject_protected_and_unknown_fields(db, field):
    with pytest.raises(ValueError):
        update.update_job(1, **{field: "value"})

    with pytest.raises(ValueError):
        update.update_application(1, **{field: "value"})