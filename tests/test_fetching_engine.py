import asyncio
import json

import httpx
import pytest

from ultron.agent import main_loop
from ultron.agent.application_queue import ApplicationQueue
from ultron.agent.prompts import get_greenhouse_job_prompt
from ultron.backend.models import Job
from ultron.core_engine.fetching_engine import (
    JOB_SOURCES,
    fetch_all_sources,
    fetch_filtered,
    get_registered_sources,
    register_source,
)
from ultron.core_engine.fetching_engine import main as fetching_main
from ultron.core_engine.fetching_engine.ashby import main as ashby_main
from ultron.core_engine.fetching_engine.ashby import single as ashby_single
from ultron.core_engine.fetching_engine.filters import filter_jobs
from ultron.core_engine.fetching_engine.lever import main as lever_main
from ultron.core_engine.fetching_engine.lever import single as lever_single
from ultron.core_engine.fetching_engine.workday import main as workday_main
from ultron.core_engine.fetching_engine.workday import single as workday_single
from ultron.core_engine.processing_engine.main import process_jobs
from ultron.db import connection, create, delete, read, update
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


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


def test_lever_fetch_jobs_parses_postings_with_mock_transport():
    captured_requests = []
    payload = [
        {
            "id": "job-uuid-1",
            "text": "Backend Software Engineer",
            "categories": {
                "location": "Bengaluru, Karnataka",
                "allLocations": ["Bengaluru, Karnataka", "Hyderabad"],
            },
            "workplaceType": "onsite",
            "createdAt": 1700000000000,
            "descriptionPlain": "Build scalable services.",
            "lists": [
                {
                    "text": "What you will do",
                    "content": "<li>Design APIs</li><li>Write tests</li>",
                },
                {
                    "text": "Requirements",
                    "content": "<li>Python &amp; SQL</li>",
                },
            ],
            "additionalPlain": "Equal opportunity employer.",
            "hostedUrl": "https://jobs.lever.co/cred/job-uuid-1",
            "applyUrl": "https://jobs.lever.co/cred/job-uuid-1/apply",
        },
        {
            "id": "job-uuid-2",
            "text": "Data Engineer",
            "categories": {"location": ""},
            "workplaceType": "remote",
            "description": "<p>Build <b>data pipelines</b>.</p>",
            "lists": [],
            "additional": "<p>Benefits included.</p>",
            "applyUrl": "https://jobs.lever.co/cred/job-uuid-2/apply",
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(str(request.url))
        return httpx.Response(200, json=payload)

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await lever_single.fetch_jobs("cred", client=client)

    jobs = asyncio.run(run())

    assert captured_requests == ["https://api.lever.co/v0/postings/cred?mode=json"]
    assert len(jobs) == 2

    first = jobs[0]
    assert first["external_id"] == "job-uuid-1"
    assert first["company"] == "cred"
    assert first["title"] == "Backend Software Engineer"
    assert first["location"] == "Bengaluru, Karnataka, Hyderabad"
    assert "Build scalable services." in first["description"]
    assert "What you will do Design APIs Write tests" in first["description"]
    assert "Requirements Python & SQL" in first["description"]
    assert "Equal opportunity employer." in first["description"]
    assert first["apply_url"] == "https://jobs.lever.co/cred/job-uuid-1"
    assert first["updated_at"] == "2023-11-14T22:13:20+00:00"
    assert first["source"] == "lever"

    second = jobs[1]
    assert second["location"] == "Remote"
    assert second["description"] == "Build data pipelines . Benefits included."
    assert second["apply_url"] == "https://jobs.lever.co/cred/job-uuid-2/apply"
    assert second["updated_at"] == ""
    assert second["source"] == "lever"


def test_lever_companies_json_loads_and_fetch_filtered_handles_errors(monkeypatch):
    companies = lever_main.load_companies()
    assert "cred" in companies
    assert "meesho" in companies
    assert len(companies) >= 5

    async def fake_fetch_jobs(company: str):
        if company == "badco":
            raise RuntimeError("boom")
        return [
            {
                "external_id": f"{company}-1",
                "company": company,
                "title": "Software Engineer",
                "location": "Bengaluru, India",
                "description": "Build APIs",
                "apply_url": f"https://jobs.lever.co/{company}/1",
                "updated_at": "",
                "source": "lever",
            },
            {
                "external_id": f"{company}-2",
                "company": company,
                "title": "Senior Software Engineer",
                "location": "Bengaluru, India",
                "description": "Lead systems",
                "apply_url": f"https://jobs.lever.co/{company}/2",
                "updated_at": "",
                "source": "lever",
            },
            {
                "external_id": f"{company}-3",
                "company": company,
                "title": "Software Engineer",
                "location": "New York, NY",
                "description": "US onsite",
                "apply_url": f"https://jobs.lever.co/{company}/3",
                "updated_at": "",
                "source": "lever",
            },
        ]

    monkeypatch.setattr(lever_main, "fetch_jobs", fake_fetch_jobs)
    monkeypatch.setattr(lever_main, "COMPANIES", ["cred", "badco"])

    filtered = asyncio.run(lever_main.fetch_filtered())

    assert len(filtered) == 1
    assert filtered[0]["external_id"] == "cred-1"
    assert filtered[0]["source"] == "lever"


def test_filter_jobs_handles_none_fields():
    jobs = [
        {"title": None, "location": "Bengaluru"},
        {"title": "Software Engineer", "location": None},
        {"title": "ML Engineer / Machine Learning Intern", "location": "Remote"},
    ]
    filtered = filter_jobs(jobs)
    assert len(filtered) == 1
    assert filtered[0]["location"] == "Remote"


def test_unified_entry_point_combines_greenhouse_and_lever_and_supports_new_sources(monkeypatch):
    assert "greenhouse" in JOB_SOURCES
    assert "lever" in JOB_SOURCES
    assert "ashby" in JOB_SOURCES
    assert "workday" in JOB_SOURCES
    assert fetch_filtered is fetch_all_sources

    async def fake_greenhouse():
        return [
            {
                "external_id": "gh-1",
                "company": "Stripe",
                "title": "Backend Engineer",
                "location": "Bengaluru",
                "description": "Payments API",
                "apply_url": "https://job-boards.greenhouse.io/stripe/jobs/1",
                "updated_at": "2026-01-01T00:00:00Z",
                "source": "greenhouse",
            }
        ]

    async def fake_lever():
        return [
            {
                "external_id": "lv-1",
                "company": "CRED",
                "title": "Software Engineer",
                "location": "Bangalore, Karnataka",
                "description": "Fintech systems",
                "apply_url": "https://jobs.lever.co/cred/lv-1",
                "updated_at": "2026-01-01T00:00:00+00:00",
                "source": "lever",
            }
        ]

    async def fake_ashby():
        return [
            {
                "external_id": "ab-1",
                "company": "Linear",
                "title": "Full Stack Engineer",
                "location": "Remote",
                "description": "Product engineering",
                "apply_url": "https://jobs.ashbyhq.com/linear/ab-1",
                "updated_at": "",
                "source": "ashby",
            }
        ]

    async def fake_workable():
        return [
            {
                "external_id": "wk-1",
                "company": "Acme",
                "title": "Software Engineer",
                "location": "Remote",
                "description": "Platform work",
                "apply_url": "https://apply.workable.com/acme/j/wk-1",
                "updated_at": "",
                "source": "workable",
            }
        ]

    monkeypatch.setattr(
        fetching_main,
        "JOB_SOURCES",
        {"greenhouse": fake_greenhouse, "lever": fake_lever, "ashby": fake_ashby},
    )

    combined = asyncio.run(fetch_all_sources())
    assert [job["source"] for job in combined] == ["greenhouse", "lever", "ashby"]

    processed = process_jobs(combined)
    assert len(processed) == 3
    assert {job["source"] for job in processed} == {"greenhouse", "lever", "ashby"}

    only_lever = asyncio.run(fetch_all_sources(sources=["lever"]))
    assert [job["source"] for job in only_lever] == ["lever"]

    with pytest.raises(ValueError, match="Unknown job source"):
        asyncio.run(fetch_all_sources(sources=["unknown_source"]))

    register_source("workable", fake_workable)
    assert "workable" in get_registered_sources()
    with_workable = asyncio.run(fetch_all_sources())
    assert [job["source"] for job in with_workable] == ["greenhouse", "lever", "ashby", "workable"]


def test_unified_entry_point_isolates_source_failures(monkeypatch):
    async def broken_greenhouse():
        raise RuntimeError("network down")

    async def working_lever():
        return [{"external_id": "1", "title": "SDE", "source": "lever"}]

    monkeypatch.setattr(
        fetching_main,
        "JOB_SOURCES",
        {"greenhouse": broken_greenhouse, "lever": working_lever},
    )

    results = asyncio.run(fetch_all_sources())
    assert len(results) == 1
    assert results[0]["source"] == "lever"


def test_ashby_fetch_jobs_parses_postings_with_mock_transport():
    captured_requests = []
    payload = {
        "apiVersion": "1",
        "jobs": [
            {
                "id": "ashby-uuid-1",
                "title": "Software Engineer",
                "location": "Bengaluru",
                "secondaryLocations": [
                    {"location": "Hyderabad"},
                    {"location": "Bengaluru"},
                ],
                "isRemote": False,
                "isListed": True,
                "workplaceType": "Hybrid",
                "publishedAt": "2026-01-15T10:30:00+00:00",
                "jobUrl": "https://jobs.ashbyhq.com/ramp/ashby-uuid-1",
                "applyUrl": "https://jobs.ashbyhq.com/ramp/ashby-uuid-1/application",
                "descriptionPlain": "Build financial infrastructure.",
            },
            {
                "id": "ashby-uuid-2",
                "title": "Data Engineer",
                "location": "",
                "secondaryLocations": [],
                "isRemote": True,
                "isListed": True,
                "workplaceType": "Remote",
                "applyUrl": "https://jobs.ashbyhq.com/ramp/ashby-uuid-2/application",
                "descriptionHtml": "<p>Build ETL pipelines.</p>",
            },
            {
                "id": "ashby-unlisted",
                "title": "Hidden Role",
                "location": "Remote",
                "isListed": False,
                "jobUrl": "https://jobs.ashbyhq.com/ramp/ashby-unlisted",
                "descriptionPlain": "Should be skipped.",
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(str(request.url))
        return httpx.Response(200, json=payload)

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await ashby_single.fetch_jobs("ramp", client=client)

    jobs = asyncio.run(run())

    assert captured_requests == ["https://api.ashbyhq.com/posting-api/job-board/ramp"]
    assert len(jobs) == 2

    first = jobs[0]
    assert first["external_id"] == "ashby-uuid-1"
    assert first["company"] == "ramp"
    assert first["title"] == "Software Engineer"
    assert first["location"] == "Bengaluru, Hyderabad"
    assert first["description"] == "Build financial infrastructure."
    assert first["apply_url"] == "https://jobs.ashbyhq.com/ramp/ashby-uuid-1"
    assert first["updated_at"] == "2026-01-15T10:30:00+00:00"
    assert first["source"] == "ashby"

    second = jobs[1]
    assert second["location"] == "Remote"
    assert second["description"] == "Build ETL pipelines."
    assert second["apply_url"] == "https://jobs.ashbyhq.com/ramp/ashby-uuid-2/application"
    assert second["updated_at"] == ""
    assert second["source"] == "ashby"


def test_ashby_companies_loading_and_fetch_filtered(tmp_path, monkeypatch):
    empty_file = tmp_path / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    assert ashby_main.load_companies(empty_file) == []

    mixed_file = tmp_path / "ashby.json"
    mixed_file.write_text(
        json.dumps([
            {"company_name": "Ramp", "board_token": "ramp"},
            {"company_name": "Linear", "slug": "linear"},
            "openai",
        ]),
        encoding="utf-8",
    )
    assert ashby_main.load_companies(mixed_file) == ["ramp", "linear", "openai"]

    async def fake_fetch_jobs(company: str):
        if company == "badco":
            raise RuntimeError("timeout")
        return [
            {
                "external_id": f"{company}-1",
                "company": company,
                "title": "Software Engineer",
                "location": "Remote",
                "description": "Build systems",
                "apply_url": f"https://jobs.ashbyhq.com/{company}/1",
                "updated_at": "",
                "source": "ashby",
            },
            {
                "external_id": f"{company}-2",
                "company": company,
                "title": "Staff Software Engineer",
                "location": "Remote",
                "description": "Senior role",
                "apply_url": f"https://jobs.ashbyhq.com/{company}/2",
                "updated_at": "",
                "source": "ashby",
            },
        ]

    monkeypatch.setattr(ashby_main, "fetch_jobs", fake_fetch_jobs)
    monkeypatch.setattr(ashby_main, "COMPANIES", ["ramp", "badco"])

    filtered = asyncio.run(ashby_main.fetch_filtered())
    assert len(filtered) == 1
    assert filtered[0]["external_id"] == "ramp-1"
    assert filtered[0]["source"] == "ashby"


def test_workday_fetch_jobs_paginates_and_parses_details_with_mock_transport():
    calls = []
    page_1_postings = [
        {
            "title": f"Software Engineer {i}",
            "externalPath": f"/job/Bengaluru/Software-Engineer-{i}_R{i}",
            "locationsText": "Bengaluru, India",
            "postedOn": "Posted Today",
            "bulletFields": [f"R{i}"],
        }
        for i in range(20)
    ]
    page_2_postings = [
        {
            "title": "Backend Engineer",
            "externalPath": "/job/Remote/Backend-Engineer_R99",
            "locationsText": "Remote",
            "postedOn": "Posted 2 Days Ago",
            "bulletFields": ["R99"],
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            assert body["limit"] == 20
            if body["offset"] == 0:
                return httpx.Response(200, json={"total": 21, "jobPostings": page_1_postings})
            if body["offset"] == 20:
                return httpx.Response(200, json={"total": 0, "jobPostings": page_2_postings})
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "jobPostingInfo": {
                        "jobDescription": "<p>Build distributed services.</p>",
                        "startDate": "2026-12-01",
                        "externalUrl": "https://8x8inc.wd5.myworkdayjobs.com/8x8_External_Careers/job/Remote/Backend-Engineer_R99",
                    }
                },
            )
        return httpx.Response(404)

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            jobs = await workday_single.fetch_jobs("8x8inc/wd5/8x8_External_Careers", client=client)
            details = await workday_single.fetch_job_detail(jobs[-1]["apply_url"], client=client)
            jobs[-1].update(details)
            return jobs

    jobs = asyncio.run(run())

    assert len(jobs) == 21
    assert calls[0] == (
        "POST",
        "https://8x8inc.wd5.myworkdayjobs.com/wday/cxs/8x8inc/8x8_External_Careers/jobs",
    )
    assert calls[1] == (
        "POST",
        "https://8x8inc.wd5.myworkdayjobs.com/wday/cxs/8x8inc/8x8_External_Careers/jobs",
    )
    assert calls[2] == (
        "GET",
        "https://8x8inc.wd5.myworkdayjobs.com/wday/cxs/8x8inc/8x8_External_Careers/job/Remote/Backend-Engineer_R99",
    )

    last = jobs[-1]
    assert last["external_id"] == "R99"
    assert last["company"] == "8x8inc"
    assert last["title"] == "Backend Engineer"
    assert last["location"] == "Remote"
    assert last["description"] == "Build distributed services."
    assert last["updated_at"] == "2026-12-01"
    assert last["source"] == "workday"
    assert (
        last["apply_url"]
        == "https://8x8inc.wd5.myworkdayjobs.com/8x8_External_Careers/job/Remote/Backend-Engineer_R99"
    )


def test_workday_retries_on_429_and_sends_browser_headers(monkeypatch):
    monkeypatch.setattr(workday_single, "RATE_LIMIT_BASE_DELAY", 0.0)
    monkeypatch.setattr(workday_single, "PAGE_DELAY_SECONDS", 0.0)

    attempts = 0
    seen_headers = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        seen_headers.append(dict(request.headers))
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={
                "total": 1,
                "jobPostings": [
                    {
                        "title": "Software Engineer",
                        "externalPath": "/job/Remote/Software-Engineer_R1",
                        "locationsText": "Remote",
                        "postedOn": "Posted Today",
                        "bulletFields": ["R1"],
                    }
                ],
            },
        )

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await workday_single.fetch_jobs("8x8inc/wd5/8x8_External_Careers", client=client)

    jobs = asyncio.run(run())
    assert attempts == 2
    assert len(jobs) == 1
    assert seen_headers[0]["origin"] == "https://8x8inc.wd5.myworkdayjobs.com"
    assert (
        seen_headers[0]["referer"]
        == "https://8x8inc.wd5.myworkdayjobs.com/8x8_External_Careers"
    )
    assert "Chrome/" in seen_headers[0]["user-agent"]


def test_workday_companies_loading_and_fetch_filtered(monkeypatch):
    companies = workday_main.load_companies()
    assert "8x8inc/wd5/8x8_External_Careers" in companies
    assert len(companies) >= 10

    async def fake_fetch_jobs(company: str):
        if company == "bad/wd1/Site":
            raise RuntimeError("timeout")
        return [
            {
                "external_id": "R1",
                "company": "8x8inc",
                "title": "Software Engineer",
                "location": "Bengaluru, India",
                "description": "",
                "apply_url": "https://8x8inc.wd5.myworkdayjobs.com/8x8_External_Careers/job/Bengaluru/R1",
                "updated_at": "Posted Today",
                "source": "workday",
            },
            {
                "external_id": "R2",
                "company": "8x8inc",
                "title": "Senior Software Engineer",
                "location": "Bengaluru, India",
                "description": "",
                "apply_url": "https://8x8inc.wd5.myworkdayjobs.com/8x8_External_Careers/job/Bengaluru/R2",
                "updated_at": "Posted Today",
                "source": "workday",
            },
        ]

    async def fake_fetch_detail(apply_url: str, client=None):
        return {"description": "Full Workday description", "updated_at": "2026-12-10"}

    monkeypatch.setattr(workday_main, "fetch_jobs", fake_fetch_jobs)
    monkeypatch.setattr(workday_main, "fetch_job_detail", fake_fetch_detail)
    monkeypatch.setattr(workday_main, "COMPANIES", ["8x8inc/wd5/8x8_External_Careers", "bad/wd1/Site"])

    filtered = asyncio.run(workday_main.fetch_filtered())
    assert len(filtered) == 1
    assert filtered[0]["external_id"] == "R1"
    assert filtered[0]["description"] == "Full Workday description"
    assert filtered[0]["updated_at"] == "2026-12-10"
    assert filtered[0]["source"] == "workday"


def test_main_loop_processes_lever_greenhouse_ashby_and_workday_jobs(db, monkeypatch):
    seen_prompts = []

    class FakeAgent:
        async def ainvoke(self, payload):
            seen_prompts.append(payload["messages"][0]["content"])
            return {"ok": True}

    async def no_discovery():
        return {"fetched": 0, "processed": 0, "saved": 0, "existing": 0, "failed": 0}

    create.add_job_to_db(
        Job(
            title="Software Engineer",
            company="Stripe",
            job_description="Build APIs",
            location="Bengaluru",
            job_url="https://job-boards.greenhouse.io/stripe/jobs/1",
            job_source="greenhouse",
            status="discovered",
            created_at="",
            updated_at="",
        )
    )
    create.add_job_to_db(
        Job(
            title="Backend Engineer",
            company="CRED",
            job_description="Build fintech",
            location="Bengaluru",
            job_url="https://jobs.lever.co/cred/abc",
            job_source="lever",
            status="discovered",
            created_at="",
            updated_at="",
        )
    )
    create.add_job_to_db(
        Job(
            title="Full Stack Engineer",
            company="Ramp",
            job_description="Build finance tools",
            location="Remote",
            job_url="https://jobs.ashbyhq.com/ramp/xyz",
            job_source="ashby",
            status="discovered",
            created_at="",
            updated_at="",
        )
    )
    create.add_job_to_db(
        Job(
            title="Software Engineer",
            company="8x8inc",
            job_description="Build cloud communications",
            location="Bengaluru",
            job_url="https://8x8inc.wd5.myworkdayjobs.com/8x8_External_Careers/job/Bengaluru/R1",
            job_source="workday",
            status="discovered",
            created_at="",
            updated_at="",
        )
    )

    monkeypatch.setattr(main_loop, "discover_greenhouse_jobs", no_discovery)
    result = asyncio.run(
        main_loop.run_main_loop(
            agent_instance=FakeAgent(),
            queue=ApplicationQueue(),
            sites=[],
            browser_closer=lambda: None,
        )
    )

    assert len(result["greenhouse_jobs"]) == 4
    assert any("Greenhouse job already stored" in prompt for prompt in seen_prompts)
    assert any("Lever job already stored" in prompt for prompt in seen_prompts)
    assert any("Ashby job already stored" in prompt for prompt in seen_prompts)
    assert any("Workday job already stored" in prompt for prompt in seen_prompts)
    assert "Workday job already stored" in get_greenhouse_job_prompt(
        {"id": 4, "title": "Software Engineer", "job_source": "workday"}
    )
