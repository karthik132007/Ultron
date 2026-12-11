import asyncio
import json
import sys
import threading
from types import ModuleType, SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.callbacks.manager import CallbackManager
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ultron.agent import main_loop
from ultron.agent.tools import browser_tools
from ultron.backend import agent_controller as controller_module
from ultron.backend import logging_config
from ultron.backend.api import browser as browser_api
from ultron.backend.api import config as config_api
from ultron.backend.api import fetching as fetching_api
from ultron.backend.api import resumes as resumes_api
from ultron.backend.api import system as system_api
from ultron.backend.app import app
from ultron.browser import config as browser_config
from ultron.browser.screencast import Screencast
from ultron.db import connection, create, delete, read, update


@pytest.fixture
def client(db, monkeypatch, tmp_path):
    log_path = tmp_path / "ultron" / "logs" / "agent.jsonl"
    monkeypatch.setattr(logging_config, "get_agent_log_path", lambda: log_path)
    monkeypatch.setattr(system_api, "get_agent_log_path", lambda: log_path)
    with TestClient(app) as test_client:
        yield test_client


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


def test_health_and_system_status(client):
    assert client.get("/").status_code == 200
    assert client.get("/health").json()["status"] == "ok"
    assert client.post("/health").json()["status"] == "ok"

    response = client.get("/system/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["agent"]["state"] in {"idle", "completed", "cancelled", "failed"}
    assert "database" in payload
    assert "browser" in payload

    info = client.get("/system/info").json()
    assert info["name"] == "Ultron"
    assert info["database_path"].endswith("db.db")


def test_system_logs_returns_recent_persisted_agent_events(client):
    controller = controller_module.AgentController()
    controller._begin("prompt", {"prompt": "not written to the log"})

    response = client.get("/system/logs?limit=1")

    assert response.status_code == 200
    payload = response.json()
    assert payload["file"] == "logs/agent.jsonl"
    assert len(payload["entries"]) == 1
    assert payload["entries"][0]["type"] == "run_started"
    assert payload["entries"][0]["message"] == "Prompt run started"
    log_contents = logging_config.get_agent_log_path().read_text(encoding="utf-8")
    assert "not written" not in log_contents


def test_agent_tool_progress_emits_and_stops_heartbeats(monkeypatch):
    monkeypatch.setattr(controller_module, "TOOL_HEARTBEAT_INTERVAL_SECONDS", 0.001)
    controller = controller_module.AgentController()
    controller._begin("prompt", {})
    handler = controller_module.AgentProgressHandler(controller)
    run_id = uuid4()

    async def exercise():
        try:
            await handler.on_tool_start(
                {"name": "get_job_listings"}, "", run_id=run_id
            )
            await asyncio.sleep(0.01)
            assert any(
                event["type"] == "tool_running"
                and "get_job_listings" in event["message"]
                for event in controller._events
            )

            await handler.on_tool_end(None, run_id=run_id)
            event_count = len(controller._events)
            await asyncio.sleep(0.01)
            assert len(controller._events) == event_count
        finally:
            await handler.aclose()

    asyncio.run(exercise())


def test_sync_tool_callback_does_not_wait_for_heartbeat(monkeypatch):
    monkeypatch.setattr(controller_module, "TOOL_HEARTBEAT_INTERVAL_SECONDS", 0.001)
    controller = controller_module.AgentController()
    controller._begin("prompt", {})
    handler = controller_module.AgentProgressHandler(controller)
    callback_manager = CallbackManager(handlers=[handler])
    run_id = uuid4()
    callback_done = threading.Event()
    callback_errors = []
    tool_run_managers = []

    def start_tool():
        try:
            tool_run_managers.append(
                callback_manager.on_tool_start(
                    {"name": "list_jobs_from_db"}, "", run_id=run_id
                )
            )
        except Exception as exc:
            callback_errors.append(exc)
        finally:
            callback_done.set()

    callback_thread = threading.Thread(target=start_tool, daemon=True)
    callback_thread.start()
    assert callback_done.wait(timeout=1)
    assert callback_errors == []
    assert any(
        event["type"] == "tool_started"
        for event in controller._events
    )

    tool_run_managers[0].on_tool_end("result")
    assert handler._tool_heartbeat_workers == {}


def test_agent_autostart_is_off_by_default(monkeypatch):
    calls = []

    def start_loop():
        calls.append("started")

    async def stop_agent(*, close_browser=False):
        return {"state": "idle"}

    monkeypatch.delenv("ULTRON_AUTOSTART_AGENT", raising=False)
    monkeypatch.setattr(controller_module.agent_controller, "start_loop", start_loop)
    monkeypatch.setattr(controller_module.agent_controller, "stop", stop_agent)

    with TestClient(app):
        pass

    assert calls == []


def test_agent_autostart_can_be_enabled(monkeypatch):
    calls = []

    def start_loop():
        calls.append("started")

    async def stop_agent(*, close_browser=False):
        return {"state": "idle"}

    monkeypatch.setenv("ULTRON_AUTOSTART_AGENT", "true")
    monkeypatch.setattr(controller_module.agent_controller, "start_loop", start_loop)
    monkeypatch.setattr(controller_module.agent_controller, "stop", stop_agent)

    with TestClient(app):
        pass

    assert calls == ["started"]


def test_job_and_application_db_endpoints(client):
    created = client.post(
        "/db/jobs",
        json={
            "title": "Backend Engineer",
            "company": "Example Corp",
            "job_description": "Build APIs",
            "location": "Remote",
            "job_url": "https://example.test/jobs/1",
            "job_source": "greenhouse",
            "status": "discovered",
        },
    )
    assert created.status_code == 200, created.text
    job = created.json()["job"]
    assert job["id"] == 1
    assert job["title"] == "Backend Engineer"

    assert client.get("/db/jobs").json()[0]["id"] == 1
    assert client.get("/db/jobs/1").json()["id"] == 1
    assert client.get(
        "/db/jobs/by-url", params={"url": "https://example.test/jobs/1"}
    ).json()["id"] == 1

    duplicate = client.post(
        "/db/jobs",
        json={"title": "Duplicate", "job_url": "https://example.test/jobs/1"},
    )
    assert duplicate.status_code == 409

    patched = client.patch("/db/jobs/1", json={"status": "saved"})
    assert patched.status_code == 200
    assert patched.json()["job"]["status"] == "saved"

    application = client.post(
        "/db/applications",
        json={
            "job_id": 1,
            "status": "Applied",
            "resume_modified": True,
            "summary_of_resume_change": "Tailored summary",
        },
    )
    assert application.status_code == 200, application.text
    application_id = application.json()["application"]["id"]
    assert application.json()["application"]["job_id"] == 1

    assert client.get("/db/applications").json()[0]["id"] == application_id
    assert client.get(f"/db/applications/{application_id}").json()["id"] == application_id
    assert client.get("/db/jobs/1/applications").json()[0]["id"] == application_id

    updated = client.patch(
        f"/db/applications/{application_id}", json={"status": "interview"}
    )
    assert updated.status_code == 200
    assert updated.json()["application"]["status"] == "interview"

    assert client.get("/db/stats").json() == {"jobs": 1, "applications": 1}

    assert client.delete(f"/db/applications/{application_id}").status_code == 200
    assert client.delete("/db/jobs/1").status_code == 200
    assert client.get("/db/jobs/1").status_code == 404
    assert client.get("/db/applications").json() == []


def test_db_endpoints_validate_missing_records_and_foreign_jobs(client):
    assert client.get("/db/jobs/404").status_code == 404
    assert client.patch("/db/jobs/404", json={"status": "saved"}).status_code == 404
    assert client.delete("/db/jobs/404").status_code == 404
    assert client.get("/db/applications/404").status_code == 404

    missing_job = client.post(
        "/db/applications", json={"job_id": 404, "status": "Applied"}
    )
    assert missing_job.status_code == 404


def test_agent_run_status_and_stop(client, monkeypatch):
    async def fake_run_main_loop(**kwargs):
        await asyncio.sleep(60)
        return {}

    controller_module.agent_controller.reset()
    monkeypatch.setattr(main_loop, "run_main_loop", fake_run_main_loop)

    response = client.post("/agent/run", json={"sites": [], "limit": 0})
    assert response.status_code == 200, response.text
    assert response.json()["running"] is True
    assert response.json()["mode"] == "loop"

    status = client.get("/agent/status").json()
    assert status["running"] is True
    assert status["state"] == "running"
    assert status["events"][0]["message"] == "Loop run started"

    conflict = client.post("/agent/run", json={})
    assert conflict.status_code == 409

    stopped = client.post("/agent/stop")
    assert stopped.status_code == 200
    assert stopped.json()["state"] == "cancelled"
    assert stopped.json()["running"] is False

    reset = client.post("/agent/reset")
    assert reset.status_code == 200
    assert reset.json()["state"] == "idle"


def test_prompt_run_exposes_tool_progress_without_tool_data(monkeypatch):
    run_id = uuid4()

    class FakeAgent:
        async def ainvoke(self, payload, *, config):
            assert payload["messages"][0]["content"] == "private prompt content"
            handler = config["callbacks"][0]
            await handler.on_tool_start(
                {"name": "get_job_listings"},
                "private tool input",
                run_id=run_id,
            )
            await handler.on_tool_end("private tool output", run_id=run_id)
            return {"ok": True}

    fake_agent_module = ModuleType("ultron.agent.agent")
    setattr(fake_agent_module, "agent", FakeAgent())
    monkeypatch.setitem(sys.modules, "ultron.agent.agent", fake_agent_module)
    controller = controller_module.AgentController()
    controller._begin("prompt", {"prompt": "private prompt content"})
    asyncio.run(controller._run_prompt("private prompt content", False))
    events = controller.status()["events"]

    assert [event["message"] for event in events] == [
        "Prompt run started",
        "Tool started: get_job_listings",
        "Tool completed: get_job_listings",
        "Agent run completed",
    ]
    assert "private" not in repr(events)


class FakeToolbox:
    def __init__(self):
        self.calls = []

    async def call(self, name, arguments, *, manual=False):
        self.calls.append((name, arguments))
        return {"ok": True, "name": name, "arguments": arguments}


def test_generic_browser_actions_and_agent_guard(client, monkeypatch):
    fake = FakeToolbox()
    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: fake)

    response = client.post(
        "/browser/actions/browser_snapshot", json={"max_elements": 5}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "browser_snapshot"
    assert fake.calls[-1] == ("browser_snapshot", {"max_elements": 5})

    response = client.post(
        "/browser/action",
        json={"name": "browser_status", "arguments": {}},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "browser_status"

    unknown = client.post("/browser/actions/not_a_tool", json={})
    assert unknown.status_code == 404


def test_browser_mutations_are_guarded_while_agent_runs(client, monkeypatch):
    async def fake_run_main_loop(**kwargs):
        await asyncio.sleep(60)
        return {}

    fake = FakeToolbox()
    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: fake)
    monkeypatch.setattr(main_loop, "run_main_loop", fake_run_main_loop)
    controller_module.agent_controller.reset()
    try:
        assert client.post("/agent/run", json={}).status_code == 200

        blocked = client.post("/browser/click", json={"ref": "e1"})
        assert blocked.status_code == 409

        readonly = client.post("/browser/actions/browser_snapshot", json={})
        assert readonly.status_code == 200

        assert client.get("/browser/tabs").status_code == 200
        close_tab = client.post(
            "/browser/actions/browser_tabs", json={"action": "close", "index": 0}
        )
        assert close_tab.status_code == 409

        forced = client.post(
            "/browser/click", params={"force": "true"}, json={"ref": "e1"}
        )
        assert forced.status_code == 200
        assert ("browser_click", {"ref": "e1"}) in fake.calls

        takeover = client.post("/browser/takeover")
        assert takeover.status_code == 200
        assert takeover.json()["agent"]["running"] is False
        assert takeover.json()["agent"]["state"] == "cancelled"
    finally:
        controller_module.agent_controller.reset()


def test_preferences_can_be_created_and_merged(client, monkeypatch, tmp_path):
    path = tmp_path / "preferences.json"
    monkeypatch.setattr(system_api, "_PREFERENCES_PATH", path)

    assert client.get("/system/preferences").json() == {}

    created = client.patch(
        "/system/preferences",
        json={"user_notes": ["Remote only"], "browser": {"headless": False}},
    )
    assert created.status_code == 200
    assert created.json()["user_notes"] == ["Remote only"]
    assert path.exists()

    merged = client.patch(
        "/system/preferences", json={"browser": {"stealth": True}}
    )
    assert merged.json()["browser"] == {"headless": False, "stealth": True}
    assert client.get("/system/preferences").json() == merged.json()


def test_browser_screenshot_returns_png(client, monkeypatch):
    class FakePage:
        url = "https://example.test/jobs/1"

        async def screenshot(self, full_page=False, type="png"):
            assert full_page is False
            assert type == "png"
            return b"fake-png-bytes"

    class FakeManager:
        async def current_page(self):
            return FakePage()

    class FakeScreenshotToolbox:
        manager = FakeManager()

    monkeypatch.setattr(
        browser_tools, "get_browser_toolbox", lambda: FakeScreenshotToolbox()
    )

    response = client.get("/browser/screenshot")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == b"fake-png-bytes"
    assert response.headers["x-ultron-page-url"] == "https://example.test/jobs/1"


def test_browser_screenshot_jpeg_and_live_ws_cdp(client, monkeypatch):
    import base64

    acknowledged = threading.Event()

    class FakeCdpSession:
        def __init__(self):
            self.handlers = {}
            self.sent = []
            self.detached = False

        def on(self, event_name, callback):
            self.handlers[event_name] = callback

        async def send(self, method, params=None):
            self.sent.append((method, params))
            if method == "Page.screencastFrameAck":
                acknowledged.set()
            if method == "Page.startScreencast":
                cb = self.handlers.get("Page.screencastFrame")
                if cb:
                    cb(
                        {
                            "data": base64.b64encode(b"fake-cdp-jpeg").decode("ascii"),
                            "sessionId": 42,
                        }
                    )

        async def detach(self):
            self.detached = True

    fake_cdp = FakeCdpSession()

    class FakeContext:
        async def new_cdp_session(self, page):
            return fake_cdp

    class FakePage:
        url = "https://example.test/jobs/2"
        context = FakeContext()

        async def screenshot(self, full_page=False, type="png", **kwargs):
            if type == "jpeg":
                return b"fake-jpeg-bytes"
            return b"fake-png-bytes"

    class FakeManager:
        def __init__(self):
            self.active_page = FakePage()
            self.screencast = Screencast(lambda: self.active_page)

        async def current_page(self):
            return self.active_page

    class FakeToolbox:
        manager = FakeManager()

    toolbox = FakeToolbox()
    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: toolbox)

    jpeg_res = client.get("/browser/screenshot", params={"format": "jpeg", "quality": 55})
    assert jpeg_res.status_code == 200
    assert jpeg_res.headers["content-type"] == "image/jpeg"
    assert jpeg_res.content == b"fake-jpeg-bytes"

    with client.websocket_connect("/browser/live?fps=10&format=jpeg&quality=60") as ws:
        assert ws.receive_bytes() == b"fake-cdp-jpeg"
        assert acknowledged.wait(timeout=2)
        with client.websocket_connect("/browser/live?fps=5") as other:
            assert other.receive_bytes() == b"fake-cdp-jpeg"
        assert not fake_cdp.detached

    with client.websocket_connect("/browser/live?format=png") as ws:
        assert ws.receive_bytes() == b"fake-png-bytes"

    methods = [m for m, _ in fake_cdp.sent]
    assert methods.count("Page.startScreencast") == 1
    assert "Page.screencastFrameAck" in methods
    assert "Page.stopScreencast" in methods
    assert fake_cdp.detached is True


def test_browser_input_dispatches_mouse_and_keyboard(client, monkeypatch):
    events = []

    class FakeMouse:
        async def move(self, x, y, steps=None):
            events.append(("move", x, y, steps))

        async def down(self, button="left", click_count=1):
            events.append(("down", button, click_count))

        async def up(self, button="left", click_count=1):
            events.append(("up", button, click_count))

        async def click(self, x, y, button="left", click_count=1):
            events.append(("click", x, y, button, click_count))

        async def wheel(self, dx, dy):
            events.append(("wheel", dx, dy))

    class FakeKeyboard:
        async def press(self, key):
            events.append(("key", key))

        async def down(self, key):
            events.append(("keydown", key))

        async def up(self, key):
            events.append(("keyup", key))

        async def type(self, text, delay=0):
            events.append(("type", text))

        async def insert_text(self, text):
            events.append(("insert_text", text))

    class FakePage:
        url = "https://example.test/"
        mouse = FakeMouse()
        keyboard = FakeKeyboard()

    class FakeManager:
        async def current_page(self):
            return FakePage()

    class FakeToolbox:
        manager = FakeManager()

    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: FakeToolbox())

    assert (
        client.post(
            "/browser/input", json={"action": "click", "x": 120, "y": 240}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/browser/input",
            json={"action": "wheel", "x": 120, "y": 240, "delta_x": 0, "delta_y": 320},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/browser/input", json={"action": "type", "text": "hello"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/browser/input", json={"action": "key", "key": "Enter"}
        ).status_code
        == 200
    )

    assert ("click", 120.0, 240.0, "left", 1) in events
    assert ("wheel", 0.0, 320.0) in events
    assert ("type", "hello") in events
    assert ("key", "Enter") in events


def test_browser_config_lists_and_persists_provider(client, monkeypatch, tmp_path):
    class FakeConfig:
        channel = None
        executable_path = None

    class FakeManager:
        config = FakeConfig()
        is_running = False

    class FakeToolbox:
        manager = FakeManager()

    options = [
        {"provider": "playwright-chromium", "label": "Playwright Chromium", "available": True},
        {"provider": "chrome", "label": "Google Chrome", "available": False},
        {"provider": "chrome-for-testing", "label": "Chrome for Testing", "available": True},
    ]

    async def get_options():
        return options

    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: FakeToolbox())
    monkeypatch.setattr(browser_api, "_browser_provider_options", get_options)
    monkeypatch.setattr(browser_api, "read_saved_browser_provider", lambda: None)
    monkeypatch.setattr(browser_config, "_BROWSER_SETTINGS_PATH", tmp_path / "browser.json")

    before = client.get("/browser/config")
    assert before.status_code == 200
    assert before.json()["provider"] == "playwright-chromium"
    assert before.json()["options"] == options

    saved = client.put("/browser/config", json={"provider": "chrome-for-testing"})
    assert saved.status_code == 200
    assert saved.json() == {
        "provider": "chrome-for-testing",
        "running": False,
        "restart_required": False,
    }
    assert FakeToolbox.manager.config.executable_path == "/opt/chrome-for-testing/chrome"
    assert json.loads((tmp_path / "browser.json").read_text(encoding="utf-8")) == {
        "provider": "chrome-for-testing"
    }

    unavailable = client.put("/browser/config", json={"provider": "chrome"})
    assert unavailable.status_code == 409

    FakeToolbox.manager.is_running = True
    changed_while_open = client.put(
        "/browser/config",
        json={"provider": "playwright-chromium"},
    )
    assert changed_while_open.status_code == 200
    assert changed_while_open.json()["restart_required"] is True

    unchanged_while_open = client.put(
        "/browser/config",
        json={"provider": "playwright-chromium"},
    )
    assert unchanged_while_open.json()["restart_required"] is False


def test_browser_config_cannot_change_while_agent_is_running(client, monkeypatch):
    monkeypatch.setattr(browser_api, "agent_controller", SimpleNamespace(running=True))

    response = client.put("/browser/config", json={"provider": "playwright-chromium"})

    assert response.status_code == 409


def test_browser_config_restores_saved_provider_on_startup(monkeypatch, tmp_path):
    settings_path = tmp_path / "browser.json"
    settings_path.write_text('{"provider": "chrome-for-testing"}', encoding="utf-8")
    monkeypatch.setattr(browser_config, "_BROWSER_SETTINGS_PATH", settings_path)
    for name in (
        "ULTRON_BROWSER_CHANNEL",
        "ULTRON_BROWSER_EXECUTABLE",
        "ULTRON_BROWSER_DEFAULT_EXECUTABLE",
        "ULTRON_BROWSER_PROVIDER",
    ):
        monkeypatch.delenv(name, raising=False)

    config = browser_config.BrowserConfig.from_env()

    assert config.channel is None
    assert config.executable_path == "/opt/chrome-for-testing/chrome"


def test_config_shortcuts_for_preferences_skills_and_projects(client, monkeypatch, tmp_path):
    monkeypatch.setattr(config_api, "_ULTRON_HOME", tmp_path)

    assert client.get("/config/preferences").json() == {}
    assert client.get("/config/skills").json() == []
    assert client.get("/config/projects").json() == []

    put_prefs = client.put(
        "/config/preferences",
        json={"user_notes": ["One page only"], "browser": {"headless": True}},
    )
    assert put_prefs.status_code == 200
    assert (tmp_path / "preferences.json").is_file()

    patch_prefs = client.patch(
        "/config/preferences",
        json={"browser": {"stealth": True}},
    )
    assert patch_prefs.status_code == 200
    assert patch_prefs.json() == {
        "user_notes": ["One page only"],
        "browser": {"headless": True, "stealth": True},
    }

    skills = ["Python", "FastAPI", "SQL"]
    put_skills = client.put("/config/skills", json=skills)
    assert put_skills.status_code == 200
    assert client.get("/config/skills").json() == skills
    assert (tmp_path / "facts" / "skills.json").is_file()

    projects = [{"name": "Ultron", "stack": ["Python", "FastAPI"]}]
    put_projects = client.put("/config/projects", json=projects)
    assert put_projects.status_code == 200
    assert client.get("/config/projects").json() == projects
    assert (tmp_path / "facts" / "projects.json").is_file()


def test_config_files_crud_and_security_guards(client, monkeypatch, tmp_path):
    ultron_home = tmp_path / "ultron_home"
    ultron_home.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")
    (ultron_home / "db.db").write_bytes(b"sqlite")
    (ultron_home / "logs").mkdir()
    (ultron_home / "logs" / "app.log").write_text("log line", encoding="utf-8")
    (ultron_home / "escape_link.txt").symlink_to(outside)

    monkeypatch.setattr(config_api, "_ULTRON_HOME", ultron_home)

    # Create JSON and text files anywhere under ~/.ultron
    assert (
        client.put(
            "/config/files/facts/custom.json",
            json={"content": {"enabled": True, "nested": {"a": 1}}},
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/config/files/data/resumes/base.tex",
            json={"content": r"\documentclass{article}"},
        ).status_code
        == 200
    )

    # Invalid JSON into .json file is rejected with 400
    bad_json = client.put(
        "/config/files/facts/broken.json",
        json={"content": "{not valid json"},
    )
    assert bad_json.status_code == 400

    # List files (excludes db.db and runtime logs by default)
    listing = client.get("/config/files").json()
    listed_paths = [entry["path"] for entry in listing["files"]]
    assert "facts/custom.json" in listed_paths
    assert "data/resumes/base.tex" in listed_paths
    assert "db.db" not in listed_paths
    assert "logs/app.log" not in listed_paths

    listing_with_runtime = client.get("/config/files", params={"include_runtime": "true"}).json()
    assert "logs/app.log" in [entry["path"] for entry in listing_with_runtime["files"]]
    assert "db.db" not in [entry["path"] for entry in listing_with_runtime["files"]]

    # Read JSON & text files (envelope and raw)
    read_json = client.get("/config/files/facts/custom.json")
    assert read_json.status_code == 200
    assert read_json.json() == {
        "path": "facts/custom.json",
        "format": "json",
        "content": {"enabled": True, "nested": {"a": 1}},
    }

    read_raw = client.get("/config/files/data/resumes/base.tex", params={"raw": "true"})
    assert read_raw.status_code == 200
    assert read_raw.text == r"\documentclass{article}"

    # Patch JSON object file
    patched = client.patch(
        "/config/files/facts/custom.json",
        json={"nested": {"b": 2}},
    )
    assert patched.status_code == 200
    assert patched.json()["content"] == {"enabled": True, "nested": {"a": 1, "b": 2}}

    # Delete file
    deleted = client.delete("/config/files/data/resumes/base.tex")
    assert deleted.status_code == 200
    assert client.get("/config/files/data/resumes/base.tex").status_code == 404

    # Protected paths and traversal / symlink escapes are blocked
    assert client.get("/config/files/db.db").status_code == 403
    assert client.put("/config/files/db.db", json={"content": "x"}).status_code == 403
    assert client.put("/config/files/bin/tectonic", json={"content": "x"}).status_code == 403
    assert client.get("/config/files/escape_link.txt").status_code == 403
    assert client.get("/config/files/..%2Fsecret.txt").status_code in {400, 403}


def test_resume_upload_saves_original_and_rejects_unsupported_or_duplicate_files(
    client, monkeypatch, tmp_path
):
    ultron_home = tmp_path / "ultron_home"
    monkeypatch.setattr(resumes_api, "_ULTRON_HOME", ultron_home)
    content = b"%PDF-1.4\nresume"

    uploaded = client.post(
        "/resumes/upload",
        files={"file": ("resume.pdf", content, "application/pdf")},
    )
    assert uploaded.status_code == 200
    payload = uploaded.json()
    saved_file = ultron_home / "data" / "resumes" / "original" / "resume.pdf"
    assert payload == {
        "file_name": "resume.pdf",
        "path": str(saved_file),
        "size_bytes": len(content),
        "status": "uploaded",
    }
    assert saved_file.read_bytes() == content

    duplicate = client.post(
        "/resumes/upload",
        files={"file": ("resume.pdf", b"new contents", "application/pdf")},
    )
    assert duplicate.status_code == 409
    assert saved_file.read_bytes() == content

    unsupported = client.post(
        "/resumes/upload",
        files={"file": ("resume.docx", b"docx", "application/vnd.openxmlformats")},
    )
    assert unsupported.status_code == 415


def test_fetching_engine_endpoints_run_without_agent_loop(client, monkeypatch):
    loop_called = []

    async def fail_if_loop_called(**kwargs):
        loop_called.append(kwargs)
        raise AssertionError("run_main_loop should not be called by /fetching/run")

    monkeypatch.setattr(main_loop, "run_main_loop", fail_if_loop_called)

    sources_resp = client.get("/fetching/sources")
    assert sources_resp.status_code == 200
    assert set(sources_resp.json()["sources"]) >= {"greenhouse", "lever", "ashby", "workday"}

    sample_listings = [
        {
            "external_id": "gh-1",
            "company": "Stripe",
            "title": "Backend Engineer",
            "location": "Bengaluru",
            "description": "Build payments APIs",
            "apply_url": "https://job-boards.greenhouse.io/stripe/jobs/1",
            "updated_at": "2026-01-01T00:00:00Z",
            "source": "greenhouse",
        },
        {
            "external_id": "lv-1",
            "company": "CRED",
            "title": "Software Engineer",
            "location": "Bangalore, Karnataka",
            "description": "Build fintech systems",
            "apply_url": "https://jobs.lever.co/cred/lv-1",
            "updated_at": "2026-01-01T00:00:00+00:00",
            "source": "lever",
        },
    ]

    async def fake_fetch_all_sources(*, sources=None):
        if sources is None:
            return sample_listings
        if "unknown" in sources:
            raise ValueError("Unknown job source: 'unknown'")
        return [job for job in sample_listings if job["source"] in sources]

    monkeypatch.setattr(fetching_api, "fetch_all_sources", fake_fetch_all_sources)

    # Preview mode (save_to_db=False, include_jobs=True)
    preview = client.post(
        "/fetching/run",
        json={"sources": ["lever"], "save_to_db": False, "include_jobs": True},
    )
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()
    assert preview_data["sources"] == ["lever"]
    assert preview_data["saved_to_db"] is False
    assert preview_data["fetched"] == 1
    assert preview_data["processed"] == 1
    assert preview_data["saved"] == 0
    assert len(preview_data["jobs"]) == 1
    assert preview_data["jobs"][0]["source"] == "lever"
    assert client.get("/db/jobs").json() == []

    # Full run saving to DB
    first_run = client.post("/fetching/run")
    assert first_run.status_code == 200, first_run.text
    first_data = first_run.json()
    assert first_data["fetched"] == 2
    assert first_data["processed"] == 2
    assert first_data["saved"] == 2
    assert first_data["existing"] == 0
    assert first_data["failed"] == 0
    assert len(client.get("/db/jobs").json()) == 2

    # Second run skips existing jobs
    second_run = client.post("/fetching/run", json={})
    assert second_run.status_code == 200
    assert second_run.json()["saved"] == 0
    assert second_run.json()["existing"] == 2

    # Unknown source returns 400
    bad_source = client.post("/fetching/run", json={"sources": ["unknown"]})
    assert bad_source.status_code == 400
    assert loop_called == []


def test_db_filtering_date_ranges_and_csv_export(client):
    import csv
    import io
    from datetime import datetime
    from ultron.db.models import ApplicationDB, JobDB

    # Seed jobs with distinct timestamps, sources, locations, and statuses
    with read.SessionLocal() as session:
        j1 = JobDB(
            title="Backend Engineer",
            company="Stripe",
            job_description="Build payments APIs",
            location="Bengaluru, India",
            job_url="https://example.test/jobs/1",
            job_source="greenhouse",
            status="discovered",
            created_at=datetime(2026, 12, 1, 9, 0, 0),
            updated_at=datetime(2026, 12, 2, 10, 0, 0),
        )
        j2 = JobDB(
            title="ML Engineer",
            company="OpenAI",
            job_description="Train models",
            location="Remote",
            job_url="https://example.test/jobs/2",
            job_source="ashby",
            status="saved",
            created_at=datetime(2026, 12, 5, 12, 0, 0),
            updated_at=datetime(2026, 12, 6, 12, 0, 0),
        )
        j3 = JobDB(
            title="Data Engineer",
            company="CRED",
            job_description="Data pipelines with Python",
            location="Bengaluru, Karnataka",
            job_url="https://example.test/jobs/3",
            job_source="lever",
            status="applied",
            created_at=datetime(2026, 12, 10, 15, 30, 0),
            updated_at=datetime(2026, 12, 10, 16, 0, 0),
        )
        session.add_all([j1, j2, j3])
        session.flush()

        a1 = ApplicationDB(
            job_id=j1.id,
            status="Applied",
            resume_modified=True,
            summary_of_resume_change="Added Stripe payments highlights",
            created_at=datetime(2026, 12, 2, 11, 0, 0),
            updated_at=datetime(2026, 12, 2, 11, 0, 0),
        )
        a2 = ApplicationDB(
            job_id=j3.id,
            status="Interview",
            resume_modified=False,
            summary_of_resume_change="",
            created_at=datetime(2026, 12, 10, 17, 0, 0),
            updated_at=datetime(2026, 12, 10, 17, 0, 0),
        )
        session.add_all([a1, a2])
        session.commit()

    # Date-range filtering on created_at
    r = client.get("/db/jobs", params={"created_from": "2026-12-05", "created_to": "2026-12-10"})
    assert r.status_code == 200
    assert [row["company"] for row in r.json()] == ["OpenAI", "CRED"]

    # Source + location + search + descending sort
    r = client.get(
        "/db/jobs",
        params={
            "job_source": "greenhouse,lever",
            "location": "bengaluru",
            "q": "Python",
            "sort_by": "created_at",
            "sort_order": "desc",
        },
    )
    assert r.status_code == 200
    assert [row["company"] for row in r.json()] == ["CRED"]

    # Count endpoint reflects active filters
    cnt = client.get("/db/jobs/count", params={"created_from": "2026-12-05"})
    assert cnt.status_code == 200
    assert cnt.json() == {"count": 2}

    # Invalid date returns 400
    bad_date = client.get("/db/jobs", params={"created_from": "not-a-date"})
    assert bad_date.status_code == 400

    # Jobs CSV export
    csv_resp = client.get(
        "/db/jobs/export",
        params={"created_from": "2026-12-05", "sort_by": "id", "sort_order": "desc"},
    )
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "ultron_jobs.csv" in csv_resp.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
    assert [row["company"] for row in rows] == ["CRED", "OpenAI"]

    # Applications filtering (date range + search on linked job company + resume_modified + count + CSV export)
    apps = client.get(
        "/db/applications",
        params={"q": "Stripe", "resume_modified": "true", "created_from": "2026-12-01", "created_to": "2026-12-03"},
    )
    assert apps.status_code == 200
    assert len(apps.json()) == 1
    assert apps.json()[0]["status"] == "Applied"

    app_cnt = client.get("/db/applications/count", params={"created_from": "2026-12-09"})
    assert app_cnt.status_code == 200
    assert app_cnt.json() == {"count": 1}

    app_csv = client.get("/db/applications/export", params={"status": "Interview"})
    assert app_csv.status_code == 200
    assert "ultron_applications.csv" in app_csv.headers["content-disposition"]
    app_rows = list(csv.DictReader(io.StringIO(app_csv.text)))
    assert len(app_rows) == 1
    assert app_rows[0]["status"] == "Interview"


