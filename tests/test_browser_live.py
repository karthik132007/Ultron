"""Opt-in live checks against a local fixture and a scratch browser profile."""

import asyncio
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from playwright.async_api import Page

from ultron.agent.tools import browser_tools
from ultron.backend.app import app
from ultron.browser.config import BrowserConfig
from ultron.browser.manager import BrowserManager
from ultron.browser.tools import BrowserToolbox

CHROME = os.getenv("ULTRON_TEST_CHROME")
pytestmark = pytest.mark.skipif(not CHROME, reason="Set ULTRON_TEST_CHROME to a full Chrome binary")


@pytest.fixture
def site():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/challenge":
                body = """<title>Just a moment...</title>
                    <button id="continue" onclick="document.title = 'Jobs';
                        this.replaceWith(Object.assign(document.createElement('input'),
                        { id: 'job' })); document.getElementById('job').focus();">Verify you are human</button>"""
            else:
                body = """<title>Jobs</title><input id="job" autofocus>
                    <script>localStorage.setItem('session', localStorage.getItem('session') ?? 'first');</script>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def manager(tmp_path):
    return BrowserManager(
        BrowserConfig(
            executable_path=CHROME,
            user_data_dir=tmp_path / "profile",
            downloads_dir=tmp_path / "downloads",
            screenshots_dir=tmp_path / "screenshots",
            enforce_whitelist=False,
        )
    )


def test_concurrent_requests_restart_profile_and_disconnect(manager, site):
    async def check():
        try:
            pages = await asyncio.gather(*(manager.current_page() for _ in range(12)))
            first = pages[0]
            assert all(page is first for page in pages)
            await first.goto(site)
            await first.evaluate("localStorage.setItem('session', 'restored')")
            await first.evaluate("document.cookie = 'login=kept; max-age=3600; path=/'")

            await manager.restart()
            page = await manager.current_page()
            assert page is not first and first.is_closed()
            await page.goto(site)
            assert await page.evaluate("localStorage.getItem('session')") == "restored"
            assert await page.evaluate("document.cookie") == "login=kept"

            # Simulate the browser disappearing without going through manager.stop().
            await manager.context.close()
            assert not manager.is_running
            recovered = await asyncio.gather(*(manager.current_page() for _ in range(4)))
            assert all(page is recovered[0] for page in recovered)
            assert recovered[0] is not page
        finally:
            await manager.stop()

    asyncio.run(asyncio.wait_for(check(), timeout=50))


def test_live_api_takeover_stream_and_restart(manager, site, monkeypatch):
    toolbox = BrowserToolbox(manager=manager)
    monkeypatch.setattr(browser_tools, "_browser_toolbox", toolbox)
    captures = []
    screenshot = Page.screenshot

    async def count_screenshot(page, **kwargs):
        captures.append(kwargs)
        return await screenshot(page, **kwargs)

    monkeypatch.setattr(Page, "screenshot", count_screenshot)

    with TestClient(app) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = pool.map(lambda _: client.post("/browser/start"), range(4))
            assert all(response.json()["running"] for response in responses)
        opened = client.post("/browser/open", json={"url": site + "/challenge"})
        assert opened.json()["bot_challenge"]["detected"]
        assert client.get("/browser/status").json()["bot_challenge"]["detected"]

        blocked = client.portal.call(toolbox.call, "browser_click", {"selector": "#continue"})
        assert not blocked["ok"] and blocked["bot_challenge"]["detected"]

        other_site = site.replace("127.0.0.1", "localhost")
        unrelated = client.portal.call(toolbox.call, "browser_open", {"url": other_site})
        assert unrelated["ok"]
        paused = client.get("/browser/status").json()["intervention_tabs"]
        assert paused[0]["url"] == site + "/challenge"
        retry = client.portal.call(
            toolbox.call, "browser_open", {"url": site + "/challenge"}
        )
        assert not retry["ok"] and retry["bot_challenge"]["detected"]
        assert client.post(
            "/browser/actions/browser_tabs", json={"action": "switch", "index": paused[0]["index"]}
        ).is_success
        assert client.post("/browser/takeover").json()["browser"]["bot_challenge"]["detected"]

        with client.websocket_connect("/browser/live") as live:
            assert live.receive_bytes().startswith(b"\xff\xd8")
            with client.websocket_connect("/browser/live?fps=10") as other:
                assert other.receive_bytes().startswith(b"\xff\xd8")
                assert client.post("/browser/click", json={"selector": "#continue"}).is_success
                assert other.receive_bytes().startswith(b"\xff\xd8")
                live.send_json({"action": "type", "text": "operator"})

                async def wait_for_input():
                    await manager.active_page.wait_for_function(
                        "document.querySelector('#job').value === 'operator'", timeout=3000
                    )

                client.portal.call(wait_for_input)
            assert "bot_challenge" not in client.get("/browser/status").json()

            allowed = client.portal.call(
                toolbox.call, "browser_fill", {"selector": "#job", "value": "engineer"}
            )
            assert allowed["ok"]
            assert client.post("/browser/stop").json()["running"] is False
            assert client.get("/browser/status").json()["running"] is False
            assert client.post("/browser/restart").json()["running"] is True
            assert live.receive_bytes().startswith(b"\xff\xd8")

        assert not captures
        assert client.get("/browser/screenshot").content.startswith(b"\x89PNG")
