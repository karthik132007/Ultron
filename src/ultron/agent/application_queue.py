import logging
from collections import deque
from threading import Lock

from sqlalchemy import select
from sqlalchemy.sql import func

from ultron.backend.models import Application, Job
from ultron.db import connection
from ultron.db.models import ApplicationDB, JobDB

logger = logging.getLogger(__name__)


class ApplicationQueue:
    """Thread-safe, in-memory queue for application and job-status writes."""

    def __init__(self, max_attempts: int = 3):
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.max_attempts = max_attempts
        self._items = deque()
        self._lock = Lock()

    def queue_application(
        self,
        job: dict | int | None = None,
        status: str = "Applied",
        resume_modified: bool = False,
        summary_of_resume_change: str = "",
        job_id: int | None = None,
    ) -> str:
        if isinstance(job, int):
            if job_id is not None:
                raise ValueError("provide either job or job_id, not both")
            job_id, job = job, None
        if job is not None and not isinstance(job, dict):
            raise TypeError("job must be a job dictionary or an integer ID")
        if job is None and job_id is None:
            raise ValueError("a job or job_id is required")

        self._enqueue({
            "kind": "application",
            "job": job,
            "job_id": job_id,
            "status": status,
            "resume_modified": resume_modified,
            "summary_of_resume_change": summary_of_resume_change,
            "attempts": 0,
        })
        return "Application write queued"

    def queue_job_status(
        self,
        job_url: str | None = None,
        status: str | None = None,
        reason: str = "",
        job_id: int | None = None,
        job: dict | None = None,
    ) -> str:
        if status is None:
            raise ValueError("status is required")
        if (job_url is None) == (job_id is None) and job is None:
            raise ValueError("provide exactly one of job_url, job_id, or job")
        if job is not None and not isinstance(job, dict):
            raise TypeError("job must be a job dictionary")
        if job is not None and (job_url is not None or job_id is not None):
            raise ValueError("provide job without job_url or job_id")

        self._enqueue({
            "kind": "job_status",
            "job": job,
            "job_url": job_url,
            "job_id": job_id,
            "status": status,
            "reason": reason,
            "attempts": 0,
        })
        return "Job status update queued"

    def _enqueue(self, item: dict) -> None:
        with self._lock:
            self._items.append(item)

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._items)

    def flush(self) -> dict:
        with self._lock:
            batch_size = len(self._items)

        summary = {
            "attempted": 0,
            "applications": 0,
            "job_status_updates": 0,
            "failed": 0,
            "dropped": 0,
        }
        for _ in range(batch_size):
            with self._lock:
                if not self._items:
                    break
                item = self._items.popleft()

            summary["attempted"] += 1
            try:
                self._process(item)
            except Exception:
                item["attempts"] += 1
                summary["failed"] += 1
                if item["attempts"] >= self.max_attempts:
                    summary["dropped"] += 1
                    logger.exception("Dropping queued %s after %s attempts", item["kind"], item["attempts"])
                else:
                    with self._lock:
                        self._items.append(item)
            else:
                if item["kind"] == "application":
                    summary["applications"] += 1
                else:
                    summary["job_status_updates"] += 1

        summary["pending"] = self.pending_count
        return summary

    @staticmethod
    def _job_values(job: dict) -> dict:
        model = Job(
            title=job.get("title") or "Unknown title",
            company=job.get("company") or "",
            job_description=job.get("job_description") or job.get("description") or "",
            location=job.get("location") or "",
            job_url=job.get("job_url") or job.get("apply_url") or job.get("url") or "",
            job_source=job.get("job_source") or job.get("source") or "unknown",
            status=job.get("status") or "discovered",
            created_at="",
            updated_at="",
        )
        return model.model_dump(exclude={"created_at", "updated_at"})

    @staticmethod
    def _resolve_job(session, item: dict) -> JobDB:
        job_id = item.get("job_id")
        job_data = item.get("job")
        if job_id is not None:
            record = session.get(JobDB, job_id)
            if record is None:
                raise LookupError(f"Job {job_id} not found")
            return record

        job_url = item.get("job_url")
        if job_data:
            job_url = job_data.get("job_url") or job_data.get("apply_url") or job_data.get("url")
        if not job_url:
            raise ValueError("queued job requires a job URL or ID")

        record = session.scalar(select(JobDB).where(JobDB.job_url == job_url))
        if record is not None:
            return record
        if not job_data:
            raise LookupError(f"Job with URL {job_url} not found")

        record = JobDB(**ApplicationQueue._job_values(job_data))
        session.add(record)
        session.flush()
        return record

    @staticmethod
    def _process(item: dict) -> None:
        with connection.SessionLocal() as session:
            with session.begin():
                job = ApplicationQueue._resolve_job(session, item)
                if item["kind"] == "application":
                    application = Application(
                        job_id=job.id,
                        status=item["status"],
                        resume_modified=item["resume_modified"],
                        summary_of_resume_change=item["summary_of_resume_change"],
                        created_at="",
                        updated_at="",
                    )
                    session.add(ApplicationDB(**application.model_dump(
                        exclude={"created_at", "updated_at"}
                    )))
                    job.status = item["status"].lower()
                else:
                    job.status = item["status"]
                    if item.get("reason"):
                        logger.info("Job %s status set to %s: %s", job.id, item["status"], item["reason"])
                job.updated_at = func.current_timestamp()