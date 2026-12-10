import asyncio
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ultron.agent import main_loop
from ultron.agent.tools import browser_tools
from ultron.backend import agent_controller as controller_module
from ultron.backend.api import system as system_api
from ultron.backend.app import app
from ultron.browser.screencast import Screencast
from ultron.db import connection, create, delete, read, update


@pytest.fixture
def client(db):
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

    conflict = client.post("/agent/run", json={})
    assert conflict.status_code == 409

    stopped = client.post("/agent/stop")
    assert stopped.status_code == 200
    assert stopped.json()["state"] == "cancelled"
    assert stopped.json()["running"] is False

    reset = client.post("/agent/reset")
    assert reset.status_code == 200
    assert reset.json()["state"] == "idle"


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


