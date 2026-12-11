import time

import pytest
from sqlalchemy import create_engine, text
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


def test_query_database_reads_joined_records_and_rejects_writes(tmp_path, monkeypatch):
    database_path = tmp_path / "agent.db"
    engine = create_engine(f"sqlite:///{database_path}")
    connection.Base.metadata.create_all(engine)
    with engine.begin() as session:
        session.execute(
            text(
                "INSERT INTO jobs "
                "(title, company, job_description, location, job_url, job_source, status) "
                "VALUES ('Software Intern', 'Example Corp', 'Build software', 'Remote', "
                "'https://example.test/intern', 'example', 'discovered')"
            )
        )
        session.execute(
            text(
                "INSERT INTO applications (job_id, status, resume_modified) "
                "VALUES (1, 'Applied', 0)"
            )
        )
    engine.dispose()
    monkeypatch.setattr(db_tools, "DB_PATH", database_path)

    result = db_tools.query_database.invoke({
        "sql": (
            "SELECT j.title, a.status FROM jobs AS j "
            "JOIN applications AS a ON a.job_id = j.id "
            "WHERE lower(j.title) LIKE '%intern%' LIMIT 20"
        )
    })

    assert result == {
        "columns": ["title", "status"],
        "rows": [["Software Intern", "Applied"]],
        "row_count": 1,
        "truncated": False,
    }

    rejected = db_tools.query_database.invoke({"sql": "DELETE FROM jobs"})
    expected_error = (
        "SQL may only read the jobs and applications tables; "
        "writes and schema changes are not allowed."
    )
    assert rejected == {"error": expected_error}
    assert db_tools.query_database.invoke({
        "sql": "SELECT name FROM sqlite_schema"
    }) == {"error": expected_error}
    assert db_tools.query_database.invoke({"sql": "SELECT COUNT(*) FROM jobs"})["rows"] == [[1]]


def test_database_tools_time_out_instead_of_blocking_the_agent(monkeypatch):
    def stuck_read(*_args, **_kwargs):
        time.sleep(0.5)
        return []

    monkeypatch.setattr(db_tools, "TOOL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(db_tools, "get_jobs", stuck_read)
    bounded = db_tools._bounded_tool(db_tools.list_jobs_from_db)

    started = time.monotonic()
    result = bounded.invoke({})

    assert time.monotonic() - started < 0.5
    assert "list_jobs_from_db did not finish within" in result


def test_query_database_caps_rows_and_rejects_multiple_statements(tmp_path, monkeypatch):
    database_path = tmp_path / "agent.db"
    engine = create_engine(f"sqlite:///{database_path}")
    connection.Base.metadata.create_all(engine)
    with engine.begin() as session:
        session.execute(
            text(
                "WITH RECURSIVE seq(value) AS ("
                "SELECT 1 UNION ALL SELECT value + 1 FROM seq WHERE value < 105"
                ") INSERT INTO jobs (title, status) "
                "SELECT 'Role ' || value, 'discovered' FROM seq"
            )
        )
    engine.dispose()
    monkeypatch.setattr(db_tools, "DB_PATH", database_path)

    result = db_tools.query_database.invoke({"sql": "SELECT id, title FROM jobs"})

    assert result["row_count"] == 100
    assert result["truncated"] is True
    assert "error" in db_tools.query_database.invoke({
        "sql": "SELECT 1; SELECT 2"
    })
