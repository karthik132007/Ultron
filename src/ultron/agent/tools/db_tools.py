from datetime import datetime
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from functools import wraps
from typing import Any

from langchain_core.tools import StructuredTool
from langchain.tools import tool

from ultron.backend.models import Application, Job
from ultron.db.connection import DB_PATH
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

MAX_SQL_LENGTH = 10_000
MAX_QUERY_SECONDS = 5
MAX_RESULT_ROWS = 100
TOOL_TIMEOUT_SECONDS = 20

_DB_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ultron-db-tool")


def _timeout_message(name: str) -> str:
    return (
        f"Database operation {name} did not finish within "
        f"{TOOL_TIMEOUT_SECONDS} seconds. It may be waiting on a database lock; "
        "retry with a narrower query."
    )


def _bounded_tool(db_tool: StructuredTool) -> StructuredTool:
    """Run a synchronous database tool in a worker with a hard deadline.

    A worker thread that ignores cancellation cannot keep the model call
    waiting; the tool returns a timeout message and the run can continue.
    """
    func = db_tool.func

    @wraps(func)
    def bounded(*args: Any, **kwargs: Any) -> Any:
        future = _DB_EXECUTOR.submit(func, *args, **kwargs)
        try:
            return future.result(timeout=TOOL_TIMEOUT_SECONDS)
        except FutureTimeout:
            future.cancel()
            return _timeout_message(db_tool.name)

    return db_tool.model_copy(update={"func": bounded})


_READ_ONLY_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}
_READABLE_TABLES = {"jobs", "applications"}


def _serialize(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    return value


@tool(
    "query_database",
    description=(
        "Run one read-only SQLite SELECT query against the jobs and applications database. "
        "Results are capped at 100 rows; writes and schema changes are rejected."
    ),
)
def query_database(sql: str) -> dict:
    """Run a bounded, read-only SQL query and return column names and rows."""
    statement = sql.strip()
    if not statement:
        return {"error": "SQL query must not be empty."}
    if len(statement) > MAX_SQL_LENGTH:
        return {"error": f"SQL query exceeds the {MAX_SQL_LENGTH}-character limit."}

    denied = [False]
    timed_out = [False]
    deadline = time.monotonic() + MAX_QUERY_SECONDS
    connection: sqlite3.Connection | None = None

    def authorize(
        action: int,
        arg1: str | None,
        arg2: str | None,
        database_name: str | None,
        trigger_name: str | None,
    ) -> int:
        del arg2, database_name, trigger_name
        if action in _READ_ONLY_ACTIONS or (
            action == sqlite3.SQLITE_READ and arg1 in _READABLE_TABLES
        ):
            return sqlite3.SQLITE_OK
        denied[0] = True
        return sqlite3.SQLITE_DENY

    def interrupt_if_overdue() -> int:
        if time.monotonic() >= deadline:
            timed_out[0] = True
            return 1
        return 0

    try:
        database_uri = f"{DB_PATH.resolve().as_uri()}?mode=ro"
        connection = sqlite3.connect(database_uri, uri=True, timeout=1)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.set_authorizer(authorize)
        connection.set_progress_handler(interrupt_if_overdue, 1000)

        cursor = connection.execute(statement)
        rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
        truncated = len(rows) > MAX_RESULT_ROWS
        rows = rows[:MAX_RESULT_ROWS]
        columns = [column[0] for column in cursor.description or ()]
        return {
            "columns": columns,
            "rows": [
                [_serialize(value) for value in row]
                for row in rows
            ],
            "row_count": len(rows),
            "truncated": truncated,
        }
    except sqlite3.Error as error:
        if timed_out[0]:
            return {"error": f"SQL query exceeded the {MAX_QUERY_SECONDS}-second time limit."}
        if denied[0]:
            return {
                "error": (
                    "SQL may only read the jobs and applications tables; "
                    "writes and schema changes are not allowed."
                )
            }
        return {"error": f"SQL query failed: {error}"}
    finally:
        if connection is not None:
            connection.close()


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
    _bounded_tool(tool_definition)
    for tool_definition in (
        query_database,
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
        delete_application_from_db,
    )
]

db_read_tools = [
    _bounded_tool(tool_definition)
    for tool_definition in (
        query_database,
        get_job_from_db,
        get_job_by_url_from_db,
        list_jobs_from_db,
        get_application_from_db,
        list_applications_from_db,
    )
]
