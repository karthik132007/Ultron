import asyncio
import json
import os
from pathlib import Path

import pytest
from langchain_core.callbacks import AsyncCallbackHandler
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ultron.agent import main_loop
from ultron.agent.application_queue import ApplicationQueue
from ultron.agent.prompts import (
    get_discovery_site_prompt,
    get_greenhouse_job_prompt,
    get_loop_system_prompt,
    get_system_prompt,
)
from ultron.backend.models import Job
from ultron.core_engine.facts_engine.main import (
    get_candidate_facts,
    get_latest_resume,
    get_resume_files,
)
from ultron.core_engine.resume_engine import build_resume, find_latex_compiler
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


def test_application_queue_creates_job_application_and_updates_status(db):
    queue = ApplicationQueue()
    listing = {
        "id": 987654,
        "title": "Software Engineer",
        "company": "Example Corp",
        "description": "Build software",
        "location": "Remote",
        "apply_url": "https://example.test/jobs/1",
        "source": "greenhouse",
    }

    queue.queue_application(listing, status="Applied", resume_modified=True, summary_of_resume_change="Clarified projects")
    summary = queue.flush()

    assert summary["applications"] == 1
    assert summary["pending"] == 0
    job = read.get_job_by_url(listing["apply_url"])
    application = read.get_applications_for_job(job["id"])[0]
    assert job["status"] == "applied"
    assert application["status"] == "Applied"
    assert application["resume_modified"] is True
    assert application["summary_of_resume_change"] == "Clarified projects"


def test_application_queue_reuses_existing_job(db):
    create.add_job_to_db(make_job())
    queue = ApplicationQueue()
    queue.queue_application({
        "title": "Updated title",
        "company": "Another company",
        "apply_url": "https://example.test/jobs/1",
        "source": "greenhouse",
    })

    summary = queue.flush()

    assert summary["applications"] == 1
    assert read.get_jobs() == [read.get_job_by_id(1)]
    assert len(read.get_applications_for_job(1)) == 1


def test_job_status_queue_updates_existing_job(db):
    create.add_job_to_db(make_job())
    queue = ApplicationQueue()
    queue.queue_job_status("https://example.test/jobs/1", "blocked", "login required")

    summary = queue.flush()

    assert summary["job_status_updates"] == 1
    assert read.get_job_by_id(1)["status"] == "blocked"


def test_failed_queue_flush_retains_operation(db, monkeypatch):
    queue = ApplicationQueue(max_attempts=3)
    queue.queue_application(job_id=404)

    summary = queue.flush()

    assert summary["failed"] == 1
    assert summary["dropped"] == 0
    assert summary["pending"] == 1
    assert queue.pending_count == 1


def test_discover_greenhouse_jobs_saves_new_and_skips_existing(db, monkeypatch):
    existing = {
        "title": "Existing role",
        "company": "Example",
        "description": "Existing",
        "location": "Remote",
        "apply_url": "https://example.test/jobs/existing",
        "source": "greenhouse",
    }
    new = {
        "title": "New role",
        "company": "Example",
        "description": "New role description",
        "location": "Bengaluru",
        "apply_url": "https://example.test/jobs/new",
        "source": "greenhouse",
    }
    create.add_job_to_db(make_job(
        title=existing["title"],
        job_url=existing["apply_url"],
    ))

    async def fetch():
        return [existing, new]

    monkeypatch.setattr(main_loop, "fetch_filtered", fetch)
    monkeypatch.setattr(main_loop, "process_jobs", lambda jobs: jobs)

    counts = asyncio.run(main_loop.discover_greenhouse_jobs())

    assert counts == {"fetched": 2, "processed": 2, "saved": 1, "existing": 1, "failed": 0}
    assert len(read.get_jobs()) == 2
    saved = read.get_job_by_url(new["apply_url"])
    assert saved["job_description"] == new["description"]
    assert saved["status"] == "discovered"


def test_discovery_sites_excludes_ats_hosts_and_preserves_order(tmp_path):
    whitelist = tmp_path / "whitelist.json"
    whitelist.write_text(json.dumps({"allowed": [
        "https://www.indeed.com/",
        "https://jobs.lever.co/",
        "https://www.naukri.com/",
        "https://apply.workable.com/",
        "https://www.linkedin.com/",
    ]}), encoding="utf-8")

    assert main_loop.discovery_sites(whitelist) == [
        "https://www.indeed.com/",
        "https://www.naukri.com/",
        "https://www.linkedin.com/",
    ]


def test_facts_engine_selects_latest_resume_and_handles_missing_files(tmp_path):
    resume_dir = tmp_path / "data" / "resumes"
    resume_dir.mkdir(parents=True)
    older = resume_dir / "old.txt"
    latest = resume_dir / "latest.tex"
    older.write_text("Old resume", encoding="utf-8")
    latest.write_text("Latest resume", encoding="utf-8")
    older.touch()
    latest.touch()
    os.utime(older, (100, 100))
    os.utime(latest, (200, 200))
    facts_dir = tmp_path / "facts"
    facts_dir.mkdir()
    about = {"full_name": "Ada Candidate", "school": "Example University"}
    (facts_dir / "about.json").write_text(json.dumps(about), encoding="utf-8")
    (facts_dir / "skills.json").write_text(json.dumps(["Python", "SQL"]), encoding="utf-8")
    projects = [{"name": "Ultron", "description": "Job search assistant"}]
    (facts_dir / "projects.json").write_text(json.dumps(projects), encoding="utf-8")
    preferences = tmp_path / "preferences.json"
    preferences.write_text(json.dumps({"user_notes": "Keep resumes to one page."}), encoding="utf-8")

    facts = get_candidate_facts(tmp_path)

    assert facts["resume"] == {
        "path": str(latest),
        "file_name": "latest.tex",
        "type": "tex",
        "content": "Latest resume",
    }
    assert facts["about"] == about
    assert facts["resumes"][0]["file_name"] == "latest.tex"
    assert facts["skills"] == ["Python", "SQL"]
    assert facts["projects"] == projects
    assert facts["user_notes"] == ["Keep resumes to one page."]
    preferences.write_text(json.dumps({"user_notes": ["Use concise bullet points.", "Keep resumes to one page."]}), encoding="utf-8")
    assert get_candidate_facts(tmp_path)["user_notes"] == ["Use concise bullet points.", "Keep resumes to one page."]
    assert get_latest_resume(tmp_path / "missing") is None
    assert get_candidate_facts(tmp_path / "missing") == {
        "resume": None,
        "resumes": [],
        "about": {},
        "skills": None,
        "projects": None,
        "user_notes": [],
    }


def test_facts_engine_reads_uploaded_original_resume(tmp_path):
    original_dir = tmp_path / "data" / "resumes" / "original"
    original_dir.mkdir(parents=True)
    original = original_dir / "resume.txt"
    original.write_text("Candidate resume text", encoding="utf-8")

    assert get_latest_resume(tmp_path / "data" / "resumes") == {
        "path": str(original),
        "file_name": "resume.txt",
        "type": "txt",
        "content": "Candidate resume text",
    }


def test_facts_engine_extracts_pdf_text_and_reads_latex_sources(tmp_path):
    original_dir = tmp_path / "data" / "resumes" / "original"
    original_dir.mkdir(parents=True)
    latex = original_dir / "resume.tex"
    latex.write_text(r"\textbf{Candidate LaTeX Resume}", encoding="utf-8")

    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=100)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref}),
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 50 Td (Candidate PDF Resume) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    with (original_dir / "resume.pdf").open("wb") as pdf_file:
        writer.write(pdf_file)

    resumes = {
        resume["type"]: resume
        for resume in get_resume_files(tmp_path / "data" / "resumes")
    }

    assert resumes["pdf"]["content"] == "Candidate PDF Resume"
    assert resumes["tex"]["content"] == r"\textbf{Candidate LaTeX Resume}"


def test_facts_engine_uses_bundled_skills_when_local_file_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "ultron.core_engine.facts_engine.main._ultron_home",
        lambda home=None: tmp_path,
    )

    facts = get_candidate_facts()
    bundled_skills = json.loads(
        (Path(__file__).parents[1] / "src/ultron/core_engine/facts_engine/skills.json").read_text(
            encoding="utf-8"
        )
    )

    assert facts["skills"] == bundled_skills


def test_loop_system_prompt_includes_persistent_user_notes():
    prompt = get_loop_system_prompt({
        "resume": None,
        "skills": ["Python"],
        "projects": [{"name": "Ultron"}],
        "user_notes": ["Keep every resume to one page."],
    })

    assert "User notes (persistent instructions)" in prompt
    assert "Keep every resume to one page." in prompt
    assert "Follow them unless they conflict with the truthfulness and safety rules" in prompt
    assert "POST /resumes/upload" in prompt
    assert "~/.ultron/facts/skills.json" in prompt
    assert "seeded from the bundled skills.json on initialization" in prompt
    assert "PDF text is extracted when available" in prompt
    assert "use get_resume to inspect all available resume sources" in prompt


def test_main_system_prompt_matches_available_tools_and_limits():
    prompt = get_system_prompt()

    assert "send_mail" in prompt
    assert "browser_snapshot" in prompt
    assert "get_greenhouse_listings" in prompt
    assert "get_job_by_url_from_db" in prompt
    assert "query_database" in prompt
    assert "CREATE TABLE IF NOT EXISTS jobs" in prompt
    assert "CREATE TABLE IF NOT EXISTS applications" in prompt
    assert "LIKE '%intern%'" in prompt
    assert "There is no auto-apply configuration" in prompt
    assert "cannot hold application evidence, tailored files, or follow-up dates" in prompt
    assert "designated mail_engine channel" not in prompt


def test_loop_prompts_render_and_explain_queue_and_discovery_rules():
    system_prompt = get_loop_system_prompt({"resume": None, "skills": [], "projects": [], "user_notes": []})
    discovery_prompt = get_discovery_site_prompt("https://www.indeed.com/")
    greenhouse_prompt = get_greenhouse_job_prompt({"id": 42, "title": "Engineer"})

    assert "queue_application_record" in system_prompt
    assert "query_database" in system_prompt
    assert "CREATE TABLE IF NOT EXISTS jobs" in system_prompt
    assert "CREATE TABLE IF NOT EXISTS applications" in system_prompt
    assert "needs_review" in system_prompt
    assert "reason is logged but not saved" in system_prompt
    assert "status is compiled" in system_prompt
    assert "does not verify PDF page count" in system_prompt
    assert "external ATS/application flows" in discovery_prompt
    assert "job_id" in greenhouse_prompt
    assert "do not queue a second status update" in greenhouse_prompt


def test_resume_engine_compiles_pdf_without_leaving_auxiliary_files(tmp_path):
    compiler = tmp_path / "tectonic"
    compiler.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "output_dir = pathlib.Path(args[args.index('--outdir') + 1])\n"
        "source = pathlib.Path(args[-1])\n"
        "(output_dir / source.with_suffix('.pdf').name).write_bytes(b'%PDF-1.4\\n')\n",
        encoding="utf-8",
    )
    compiler.chmod(0o755)

    result = build_resume("\\documentclass{article}", "tailored_resume", tmp_path, compiler=compiler)

    assert (tmp_path / "tailored_resume.tex").read_text(encoding="utf-8") == "\\documentclass{article}"
    assert result["status"] == "compiled"
    assert result["pdf_path"] == str((tmp_path / "tailored_resume.pdf").resolve())
    assert (tmp_path / "tailored_resume.pdf").read_bytes() == b"%PDF-1.4\n"
    assert {path.name for path in tmp_path.iterdir()} == {"tectonic", "tailored_resume.tex", "tailored_resume.pdf"}


def test_resume_engine_reports_compilation_failure_and_removes_stale_pdf(tmp_path):
    compiler = tmp_path / "tectonic"
    compiler.write_text("#!/bin/sh\necho 'LaTeX error' >&2\nexit 1\n", encoding="utf-8")
    compiler.chmod(0o755)
    stale_pdf = tmp_path / "tailored_resume.pdf"
    stale_pdf.write_bytes(b"stale")

    result = build_resume("\\documentclass{article}", "tailored_resume", tmp_path, compiler=compiler)

    assert result["status"] == "compile_failed"
    assert result["pdf_path"] is None
    assert "LaTeX error" in result["log"]
    assert not stale_pdf.exists()


def test_resume_engine_reports_compiler_timeout(tmp_path):
    compiler = tmp_path / "tectonic"
    compiler.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(2)\n", encoding="utf-8")
    compiler.chmod(0o755)

    result = build_resume("\\documentclass{article}", "timed_out", tmp_path, compiler=compiler, timeout=0.05)

    assert result["status"] == "compile_failed"
    assert "timed out" in result["message"]
    assert result["pdf_path"] is None


def test_resume_engine_reports_missing_compiler(tmp_path, monkeypatch):
    monkeypatch.setattr("ultron.core_engine.resume_engine.main.find_latex_compiler", lambda: None)
    (tmp_path / "tailored_resume.pdf").write_bytes(b"stale")

    result = build_resume("\\documentclass{article}", "tailored_resume", tmp_path)

    assert result["status"] == "compiler_missing"
    assert result["pdf_path"] is None
    assert (tmp_path / "tailored_resume.tex").exists()
    assert not (tmp_path / "tailored_resume.pdf").exists()


def test_resume_engine_real_compilation_when_compiler_is_available(tmp_path):
    compiler = find_latex_compiler()
    if compiler is None:
        pytest.skip("No supported LaTeX compiler is installed")

    result = build_resume(
        "\\documentclass{article}\\begin{document}Ultron\\end{document}",
        "real_compile",
        tmp_path,
        compiler=compiler,
    )

    assert result["status"] == "compiled", result
    assert result["pdf_path"] is not None
    assert (tmp_path / "real_compile.pdf").is_file()


def test_run_main_loop_processes_sites_before_greenhouse_jobs(db, monkeypatch):
    order = []
    configs = []

    class FakeAgent:
        async def ainvoke(self, payload, config=None):
            content = payload["messages"][0]["content"]
            order.append(content)
            configs.append(config)
            return {"ok": True}

    async def no_discovery():
        return {"fetched": 0, "processed": 0, "saved": 0, "existing": 0, "failed": 0}

    create.add_job_to_db(make_job())
    monkeypatch.setattr(main_loop, "discover_greenhouse_jobs", no_discovery)
    monkeypatch.setattr(main_loop, "get_jobs", lambda **kwargs: [read.get_job_by_id(1)])
    queue = ApplicationQueue()
    callbacks = [AsyncCallbackHandler()]

    result = asyncio.run(main_loop.run_main_loop(
        agent_instance=FakeAgent(),
        queue=queue,
        sites=["https://www.indeed.com/", "https://www.naukri.com/"],
        browser_closer=lambda: None,
        callbacks=callbacks,
    ))

    assert len(result["sites"]) == 2
    assert len(result["greenhouse_jobs"]) == 1
    assert "https://www.indeed.com/" in order[0]
    assert "https://www.naukri.com/" in order[1]
    assert "Greenhouse job already stored" in order[2]
    assert configs == [{"callbacks": callbacks}] * 3
    assert result["final_flush"]["pending"] == 0


def test_run_main_loop_uses_cached_jobs_and_keeps_browser_discovery(db, monkeypatch):
    seen_prompts = []
    discovery_url = "https://www.wellfound.com/"

    class FakeAgent:
        async def ainvoke(self, payload, config=None):
            seen_prompts.append(payload["messages"][0]["content"])
            return {"ok": True}

    async def fail_if_feed_fetch_runs():
        raise AssertionError("agent loop must not fetch ATS feeds")

    monkeypatch.setattr(main_loop, "discover_greenhouse_jobs", fail_if_feed_fetch_runs)
    monkeypatch.setattr(main_loop, "count_jobs", lambda **kwargs: 12)
    monkeypatch.setattr(main_loop, "discovery_sites", lambda: [discovery_url])
    monkeypatch.setattr(main_loop, "get_jobs", lambda **kwargs: [])

    result = asyncio.run(
        main_loop.run_main_loop(
            agent_instance=FakeAgent(),
            queue=ApplicationQueue(),
            browser_closer=lambda: None,
        )
    )

    assert result["discovery"] == {
        "source": "database",
        "cached": 12,
        "fetched": 0,
        "saved": 0,
    }
    assert len(result["sites"]) == 1
    assert discovery_url in seen_prompts[0]