import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ultron.agent.tools import db_tools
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


def make_job_args(**overrides):
    values = {
        "title": "Software Engineer",
        "company": "Example Corp",
        "job_description": "Build software",
        "location": "Remote",
        "job_url": "https://example.test/jobs/1",
        "job_source": "Example",
        "status": "discovered"
    }
    values.update(overrides)
    return values


def test_job_and_application_tools_crud_flow(db):
    assert db_tools.save_job_to_db.invoke(make_job_args()) == "Job 1 added to DataBase"

    job = db_tools.get_job_from_db.invoke({"job_id": 1})
    assert job["id"] == 1
    assert isinstance(job["created_at"], str)
    assert db_tools.list_jobs_from_db.invoke({"status": "discovered", "company": "Example Corp"}) == [job]

    assert db_tools.update_job_in_db.invoke({"job_id": 1, "company": "Updated Corp"}) == "Job 1 updated in DataBase"
    updated_job = db_tools.get_job_from_db.invoke({"job_id": 1})
    assert updated_job["company"] == "Updated Corp"

    assert db_tools.save_application_to_db.invoke({"job_id": 1}) == "Application 1 added to DataBase"
    application = db_tools.get_application_from_db.invoke({"application_id": 1})
    assert application["job_id"] == 1
    assert isinstance(application["updated_at"], str)
    assert db_tools.list_applications_from_db.invoke({"job_id": 1}) == [application]

    assert db_tools.update_application_in_db.invoke({
        "application_id": 1,
        "status": "interview",
        "resume_modified": True
    }) == "Application 1 updated in DataBase"
    updated_application = db_tools.get_application_from_db.invoke({"application_id": 1})
    assert updated_application["status"] == "interview"
    assert updated_application["resume_modified"] is True

    assert db_tools.delete_application_from_db.invoke({"application_id": 1}) == "Application 1 deleted from DataBase"
    assert db_tools.delete_job_from_db.invoke({"job_id": 1}) == "Job 1 deleted from DataBase"


def test_job_tools_handle_duplicate_urls_and_missing_reads(db):
    args = make_job_args()
    db_tools.save_job_to_db.invoke(args)

    duplicate_result = db_tools.save_job_to_db.invoke(args)
    assert "already exists" in duplicate_result
    assert db_tools.get_job_by_url_from_db.invoke({"job_url": args["job_url"]})["id"] == 1
    assert "not found" in db_tools.get_job_from_db.invoke({"job_id": 404})
    assert "not found" in db_tools.get_job_by_url_from_db.invoke({"job_url": "https://example.test/missing"})
    assert db_tools.list_jobs_from_db.invoke({"company": "Missing Corp"}) == []


def test_application_tools_handle_missing_job_and_reads(db):
    result = db_tools.save_application_to_db.invoke({"job_id": 404})
    assert "not found" in result
    assert "not found" in db_tools.get_application_from_db.invoke({"application_id": 404})
    assert db_tools.list_applications_from_db.invoke({"job_id": 404}) == []


def test_update_tools_reject_empty_updates(db):
    assert "no fields" in db_tools.update_job_in_db.invoke({"job_id": 404})
    assert "no fields" in db_tools.update_application_in_db.invoke({"application_id": 404})