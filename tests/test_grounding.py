import asyncio
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ultron.agent import helpers, main_loop
from ultron.agent.application_queue import ApplicationQueue
from ultron.agent.grounding import GroundingGuard, find_unsupported_claims
from ultron.agent.prompts import get_loop_system_prompt, get_system_prompt
from ultron.agent.tools import browser_tools, loop_tools
from ultron.backend.models import Application, Job
from ultron.db import connection, create, delete, read, update


@pytest.fixture
def db(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    connection.Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine)
    for module in (create, read, update, delete):
        monkeypatch.setattr(module, "SessionLocal", session_local)
    monkeypatch.setattr(connection, "SessionLocal", session_local)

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
        "job_source": "greenhouse",
        "status": "discovered",
        "created_at": "",
        "updated_at": "",
    }
    values.update(overrides)
    return Job(**values)


def make_application(job_id):
    return Application(
        job_id=job_id,
        status="Applied",
        resume_modified=False,
        summary_of_resume_change="",
        created_at="",
        updated_at="",
    )


def get_tool(tools, name):
    return next(candidate for candidate in tools if candidate.name == name)


def observed_submission(guard, url="https://example.test/jobs/1"):
    guard.after_browser_call("browser_open", {"url": url}, {"url": url})
    guard.after_browser_call("browser_click", {"text": "Submit"}, {"clicked": "Submit", "url": url})
    guard.after_browser_call(
        "browser_extract_text",
        {},
        {"text": "Application submitted successfully. Confirmation number 12345.", "url": url},
    )


def test_submission_evidence_must_be_read_after_successful_action(db):
    create.add_job_to_db(make_job())
    guard = GroundingGuard()
    job_url = "https://example.test/jobs/1"
    guard.after_browser_call("browser_open", {}, {"url": job_url})
    guard.after_browser_call("browser_extract_text", {}, {"text": "Application submitted successfully.", "url": job_url})

    assert guard.validate_application(
        job_id=1,
        job=None,
        status="Applied",
        confirmation_evidence="Application submitted successfully",
    )

    guard.after_browser_call("browser_click", {}, {"clicked": "Submit", "url": job_url})
    guard.after_browser_call("browser_extract_text", {}, {"text": "Application submitted successfully.", "url": job_url})
    assert guard.validate_application(
        job_id=1,
        job=None,
        status="Applied",
        confirmation_evidence="Application submitted successfully",
    ) is None


def test_filled_or_echoed_values_do_not_count_as_page_evidence(db):
    create.add_job_to_db(make_job())
    guard = GroundingGuard()
    job_url = "https://example.test/jobs/1"
    guard.after_browser_call("browser_open", {}, {"url": job_url})
    guard.after_browser_call("browser_click", {}, {"clicked": "Submit", "url": job_url})
    guard.after_browser_call(
        "browser_snapshot",
        {},
        {
            "url": job_url,
            "elements": [{"name": "Comment", "value": "Application submitted successfully"}],
        },
    )

    assert "not observed" in guard.validate_application(
        job_id=1,
        job=None,
        status="Applied",
        confirmation_evidence="Application submitted successfully",
    )


def test_browser_wrappers_record_successful_reads_for_the_guard(monkeypatch, db):
    url = "https://example.test/jobs/1"

    class FakeBrowser:
        async def call(self, name, arguments):
            if name == "browser_open":
                return {"url": url}
            if name == "browser_click":
                return {"clicked": "Submit", "url": url}
            return {"text": "Application submitted successfully", "url": url}

    create.add_job_to_db(make_job())
    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: FakeBrowser())
    guard = GroundingGuard()
    tools = browser_tools.get_browser_tools(guard)
    asyncio.run(get_tool(tools, "browser_open").ainvoke({"url": url}))
    asyncio.run(get_tool(tools, "browser_click").ainvoke({"text": "Submit"}))
    asyncio.run(get_tool(tools, "browser_extract_text").ainvoke({}))

    assert guard.validate_application(
        job_id=1,
        job=None,
        status="Applied",
        confirmation_evidence="Application submitted successfully",
    ) is None


def test_application_tool_rejects_unknown_job_and_wrong_assigned_job(db):
    create.add_job_to_db(make_job())
    create.add_job_to_db(make_job(title="Other Role", job_url="https://example.test/jobs/2"))
    queue = ApplicationQueue()
    guard = GroundingGuard()
    observed_submission(guard)
    tool = get_tool(loop_tools.build_loop_tools(queue, guard), "queue_application_record")

    unknown = tool.invoke({"job_id": 999, "confirmation_evidence": "Application submitted successfully"})
    assert unknown.startswith("REJECTED:")
    assert "does not exist" in unknown

    guard.begin_unit(job_id=1, job_url="https://example.test/jobs/1")
    observed_submission(guard)
    wrong_job = tool.invoke({"job_id": 2, "confirmation_evidence": "Application submitted successfully"})
    assert wrong_job.startswith("REJECTED:")
    assert "assigned" in wrong_job
    assert queue.pending_count == 0


def test_application_tool_accepts_only_observed_confirmation_and_flushes(db):
    create.add_job_to_db(make_job())
    queue = ApplicationQueue()
    guard = GroundingGuard()
    observed_submission(guard)
    tool = get_tool(loop_tools.build_loop_tools(queue, guard), "queue_application_record")

    response = tool.invoke({
        "job_id": 1,
        "confirmation_evidence": "Application submitted successfully",
    })

    assert response == "Application write queued"
    audit = guard.summary()
    assert audit["accepted_writes"][0]["evidence"] == "Application submitted successfully"
    assert queue.flush()["applications"] == 1
    assert len(read.get_applications_for_job(1)) == 1


def test_application_tool_rejects_unseen_url_and_duplicate_application(db):
    create.add_job_to_db(make_job())
    create.add_job_to_db(make_job(title="Other Role", job_url="https://example.test/jobs/2"))
    create.add_application_to_db(make_application(1))
    queue = ApplicationQueue()
    guard = GroundingGuard()
    observed_submission(guard)
    tool = get_tool(loop_tools.build_loop_tools(queue, guard), "queue_application_record")

    duplicate = tool.invoke({"job_id": 1, "confirmation_evidence": "Application submitted successfully"})
    assert duplicate.startswith("REJECTED:")
    assert "already has an application" in duplicate

    unseen = tool.invoke({
        "job": {
            "title": "Other Role",
            "company": "Example Corp",
            "job_url": "https://example.test/jobs/2",
        },
        "confirmation_evidence": "Application submitted successfully",
    })
    assert unseen.startswith("REJECTED:")
    assert "not visited or observed" in unseen
    assert queue.pending_count == 0


def test_status_tool_rejects_unseen_urls_bad_status_and_applied_bypass(db):
    create.add_job_to_db(make_job())
    queue = ApplicationQueue()
    guard = GroundingGuard()
    tool = get_tool(loop_tools.build_loop_tools(queue, guard), "queue_job_status_update")

    unseen = tool.invoke({
        "job_url": "https://example.test/unseen",
        "status": "blocked",
        "reason": "Could not inspect the page",
    })
    assert unseen.startswith("REJECTED:")
    assert "not visited or observed" in unseen

    for status in ("applied", "invented"):
        rejected = tool.invoke({"job_id": 1, "status": status, "reason": "Agent claims success"})
        assert rejected.startswith("REJECTED:")
    missing_reason = tool.invoke({"job_id": 1, "status": "blocked"})
    assert missing_reason.startswith("REJECTED:")
    assert "reason is required" in missing_reason
    assert queue.pending_count == 0


def test_new_job_requires_observed_title_company_and_url(db):
    queue = ApplicationQueue()
    guard = GroundingGuard()
    tool = get_tool(loop_tools.build_loop_tools(queue, guard), "queue_job_status_update")
    url = "https://example.test/jobs/new"
    guard.after_browser_call("browser_open", {}, {"url": url})
    guard.after_browser_call("browser_extract_text", {}, {"text": "A role with no employer identified", "url": url})
    job = {"title": "Software Engineer", "company": "Example Corp", "job_url": url}

    result = tool.invoke({"job": job, "status": "prepared", "reason": "Role reviewed"})

    assert result.startswith("REJECTED:")
    assert "title was not observed" in result
    assert queue.pending_count == 0


def test_upload_guard_allows_only_existing_pdfs_under_resume_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    resume_dir = tmp_path / ".ultron" / "data" / "resumes"
    resume_dir.mkdir(parents=True)
    pdf = resume_dir / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    tex = resume_dir / "resume.tex"
    tex.write_text("resume", encoding="utf-8")
    outside_pdf = tmp_path / "outside.pdf"
    outside_pdf.write_bytes(b"%PDF-1.4")
    guard = GroundingGuard()

    guard.before_browser_call("browser_upload", {"files": [str(pdf)]})
    for path in (tex, outside_pdf, resume_dir / "missing.pdf"):
        with pytest.raises(ValueError, match="Upload rejected"):
            guard.before_browser_call("browser_upload", {"files": [str(path)]})


def test_resume_claim_checker_detects_unsupported_contact_and_metrics():
    latex = r"""Email jane@example.com; built 12 services with 40% faster response in 2024; 5x growth; https://example.com; call +1 (555) 123-4567."""
    unsupported = find_unsupported_claims(latex, "Python developer")

    assert "jane@example.com" in unsupported
    assert "40%" in unsupported
    assert "2024" in unsupported
    assert "5x" in unsupported
    assert "https://example.com" in unsupported
    assert "+1 (555) 123-4567" in unsupported

    supported = find_unsupported_claims(
        r"Email jane@example.com; 40\% in 2024; 5x growth; https://example.com; +1 (555) 123-4567.",
        "jane@example.com 40% 2024 5x https://example.com +1 (555) 123-4567",
    )
    assert supported == []


def test_resume_tool_refuses_pdf_only_and_unsupported_claims(monkeypatch):
    monkeypatch.setattr(loop_tools, "get_candidate_facts", lambda: {
        "resume": {"path": "/candidate/resume.pdf", "type": "pdf"},
        "skills": ["Python"],
        "projects": [],
    })
    tool = get_tool(loop_tools.build_loop_tools(ApplicationQueue()), "build_tailored_resume")

    result = tool.invoke({"latex_source": "Resume text", "output_name": "resume"})
    assert result["status"] == "insufficient_facts"

    monkeypatch.setattr(loop_tools, "get_candidate_facts", lambda: {
        "resume": {"path": "/candidate/resume.txt", "type": "txt", "content": "Python developer"},
        "skills": ["Python"],
        "projects": [],
    })
    result = tool.invoke({
        "latex_source": r"Python developer; delivered 99% improvement in 2024.",
        "output_name": "resume",
    })
    assert result["status"] == "unsupported_claims"
    assert "99%" in result["unsupported_claims"]
    assert "2024" in result["unsupported_claims"]


def test_get_resume_tool_returns_resume_inventory(monkeypatch):
    resumes = [
        {
            "path": "/home/user/.ultron/data/resumes/original/resume.tex",
            "file_name": "resume.tex",
            "type": "tex",
            "content": "Candidate resume source",
        }
    ]
    monkeypatch.setattr(loop_tools, "get_resume_files", lambda: resumes)
    tool = get_tool(loop_tools.build_loop_tools(ApplicationQueue()), "get_resume")

    assert tool.invoke({}) == resumes


def test_loop_prompt_calls_missing_candidate_facts_unknown():
    prompt = get_loop_system_prompt({
        "resume": None,
        "skills": None,
        "projects": None,
        "user_notes": [],
    })

    assert "Treat each unavailable item as unknown" in prompt
    assert "readable resume text" in prompt
    assert "candidate profile details in facts/about.json" in prompt
    assert "nothing was queued or performed" in prompt


def test_main_prompt_and_llm_default_emphasize_grounding(monkeypatch):
    prompt = get_system_prompt()
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr(helpers, "ChatDeepSeek", lambda **kwargs: kwargs)

    assert "Tool output is the only source of truth" in prompt
    assert "If a tool says REJECTED" in prompt
    assert helpers.create_llm("test-model")["temperature"] == 0


def test_main_loop_unit_result_includes_grounding_and_flush_summary(db, monkeypatch):
    class FakeAgent:
        async def ainvoke(self, payload):
            return {"messages": payload["messages"]}

    async def no_discovery():
        return {"fetched": 0, "processed": 0, "saved": 0, "existing": 0, "failed": 0}

    monkeypatch.setattr(main_loop, "discover_greenhouse_jobs", no_discovery)
    monkeypatch.setattr(main_loop, "get_jobs", lambda **kwargs: [])
    result = asyncio.run(main_loop.run_main_loop(
        agent_instance=FakeAgent(),
        queue=ApplicationQueue(),
        sites=["https://www.indeed.com/"],
        browser_closer=lambda: None,
    ))

    assert result["sites"][0]["flush"]["pending"] == 0
    assert result["sites"][0]["grounding"] == {
        "accepted_writes": [],
        "rejected_writes": [],
        "visited_urls_count": 0,
    }