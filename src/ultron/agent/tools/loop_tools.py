import json
from pathlib import Path

from langchain.tools import tool

from ultron.agent.application_queue import ApplicationQueue
from ultron.agent.grounding import GroundingGuard, find_unsupported_claims
from ultron.core_engine.facts_engine import get_candidate_facts, get_resume_files
from ultron.core_engine.resume_engine import build_resume

application_queue = ApplicationQueue()


@tool("get_candidate_facts", description="Get the candidate profile, latest resume, skills, projects, and persistent user notes")
def candidate_facts() -> dict:
    """Return candidate profile metadata, resume files, and user notes."""
    return get_candidate_facts()


@tool(
    "get_resume",
    description="Read available resume files; PDF text is extracted when possible and paths are returned for verified uploads",
)
def resume_files() -> list[dict[str, str | None]]:
    """Return resume text and metadata for files in the original and resume directories."""
    return get_resume_files()


def build_loop_tools(
    queue: ApplicationQueue | None = None,
    guard: GroundingGuard | None = None,
) -> list:
    write_queue = queue or application_queue

    @tool("build_tailored_resume", description="Save and compile truthful tailored LaTeX; check status and pdf_path before uploading")
    def tailored_resume(latex_source: str, output_name: str, output_dir: str | None = None) -> dict:
        """Save the supplied LaTeX source and compile it to PDF when a compiler is available."""
        facts = get_candidate_facts()
        resume = facts.get("resume")
        resume_texts = [
            item["content"]
            for item in facts.get("resumes", [])
            if isinstance(item, dict)
            and isinstance(item.get("content"), str)
            and item["content"].strip()
        ]
        if not resume_texts and isinstance(resume, dict):
            content = resume.get("content")
            if isinstance(content, str) and content.strip():
                resume_texts = [content]
        if not resume_texts:
            return {
                "status": "insufficient_facts",
                "message": "Resume tailoring requires readable resume text; no readable resume file is available.",
                "pdf_path": None,
            }
        corpus = "\n".join((
            *resume_texts,
            json.dumps(facts.get("about"), ensure_ascii=False, default=str),
            json.dumps(facts.get("skills"), ensure_ascii=False, default=str),
            json.dumps(facts.get("projects"), ensure_ascii=False, default=str),
        ))
        unsupported = find_unsupported_claims(latex_source, corpus)
        if unsupported:
            return {
                "status": "unsupported_claims",
                "message": "Resume source contains contact or quantified claims not found in candidate facts.",
                "unsupported_claims": unsupported,
                "pdf_path": None,
            }
        return build_resume(latex_source, output_name, Path(output_dir) if output_dir else None)

    @tool(
        "queue_application_record",
        description="Queue an application only with a verbatim page confirmation quote read after a successful click or press",
    )
    def queue_application_record(
        job: dict | None = None,
        job_id: int | None = None,
        status: str = "Applied",
        resume_modified: bool = False,
        summary_of_resume_change: str = "",
        confirmation_evidence: str = "",
    ) -> str:
        """Queue an application for an existing job or a supplied listing."""
        if guard is not None:
            error = guard.validate_application(
                job_id=job_id,
                job=job,
                status=status,
                confirmation_evidence=confirmation_evidence,
            )
            if error:
                guard.reject_write("application", error)
                return f"REJECTED: {error}"
        try:
            response = write_queue.queue_application(
                job=job,
                job_id=job_id,
                status=status,
                resume_modified=resume_modified,
                summary_of_resume_change=summary_of_resume_change,
            )
        except (TypeError, ValueError) as error:
            if guard is not None:
                guard.reject_write("application", str(error))
            return f"REJECTED: {error}"
        if guard is not None:
            guard.accept_write(
                "application",
                evidence=confirmation_evidence,
                job_id=job_id,
                job=job,
                status=status,
            )
        return response

    @tool("queue_job_status_update", description="Queue a job status change for durable database storage")
    def queue_job_status_update(
        status: str,
        job_url: str | None = None,
        job_id: int | None = None,
        reason: str = "",
        job: dict | None = None,
    ) -> str:
        """Queue a status update by database ID, URL, or supplied listing."""
        if guard is not None:
            error = guard.validate_job_status(
                status=status,
                reason=reason,
                job_id=job_id,
                job_url=job_url,
                job=job,
            )
            if error:
                guard.reject_write("job_status", error)
                return f"REJECTED: {error}"
        try:
            response = write_queue.queue_job_status(
                status=status,
                job_url=job_url,
                job_id=job_id,
                reason=reason,
                job=job,
            )
        except (TypeError, ValueError) as error:
            if guard is not None:
                guard.reject_write("job_status", str(error))
            return f"REJECTED: {error}"
        if guard is not None:
            guard.accept_write("job_status", reason=reason, status=status, job_id=job_id, job=job)
        return response

    @tool("get_queue_status", description="Check the number of pending database writes")
    def get_queue_status() -> dict:
        """Return the number of queued database writes."""
        return {"pending": write_queue.pending_count}

    return [
        candidate_facts,
        resume_files,
        tailored_resume,
        queue_application_record,
        queue_job_status_update,
        get_queue_status,
    ]


loop_tools = build_loop_tools()