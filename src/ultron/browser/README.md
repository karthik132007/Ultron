# Ultron browser engine

Playwright-based browser automation for the job-application agent. It owns a
real Chromium session, keeps the login profile on disk, and exposes small,
LLM-friendly actions (open, snapshot, click, type, upload, screenshot, tabs...).

The FastAPI dashboard and the agent use the same browser toolbox and active
tab. Playwright maintains one connection to the managed Chromium process for
the lifetime of the persistent context.

## Architecture audit and migration

Compared Ultron at `34fa768` with [Comrade at `7ba6cfe`](https://github.com/karthik132007/Comrade/tree/7ba6cfe7183cd88ffc9da13dd5ef654bf9e28be8).

| Area | Comrade | Ultron before this change | Ultron migration |
| --- | --- | --- | --- |
| Process and profile | `browser_driver.rs` manages and can adopt a profile-owned process. `provision.rs` installs full Chrome for Testing on demand. | Playwright launches a persistent context against `~/.ultron/browser_profile`. Concurrent starts and stop/start could race. | Serialize start, stop and restart in one manager. Build full Chrome for Testing into Docker and keep the existing profile path and Playwright Chromium option. |
| Transport and navigation | `cdp_transport.rs` reuses a loopback WebSocket per target, multiplexes replies and events, and invalidates closed sessions. `browser.rs` maps agent tools onto CDP. | Playwright owns process launch, CDP, locators, downloads and existing article/form interactions. | Keep Playwright's persistent private CDP pipe and locator semantics. Attach one page CDP session for compatible live viewers. The next browser request after a disconnect can reopen the profile. |
| Live rendering | `docs/BROWSER.md` and the stream code describe JPEG over a Tauri channel, capped buffering and frontend decode acknowledgements. | The FastAPI WebSocket opened a CDP session per viewer, took an initial screenshot, and scheduled an acknowledgement task per frame. | Share one JPEG source with bounded queues and a single acknowledgement worker. Preserve binary WebSocket input/output, screenshot endpoints, and the legacy formats. |
| Local integration | The desktop shell and agent share a tab with ownership and streaming logic in the Rust host. | FastAPI, the agent toolbox, the login CLI and Docker use the same browser package. | Preserve takeover from the dashboard and use the persistent profile for permitted manual logins. Add intervention metadata and verify lifecycle, input and streaming with a local fixture. |

The changes follow that order. The manager and CDP lifecycle come first,
followed by streaming, takeover and intervention handling, container
provisioning, and regression checks. The Playwright pipe keeps the DevTools
transport private without a localhost HTTP or WebSocket listener.

## Layout

| File | Purpose |
| --- | --- |
| `config.py` | `BrowserConfig` — profile path, timeouts, viewport, env overrides |
| `manager.py` | `BrowserManager` — launches/owns the persistent context and tabs |
| `screencast.py` | Shared CDP JPEG producer and bounded live-view queues |
| `challenges.py` | Status for verification and external sign-in interventions |
| `security.py` | `DomainWhitelist` — blocks navigation outside `whitelist.json` |
| `perception.py` | Page snapshot: interactive elements with stable refs, ARIA tree, text |
| `actions.py` | `BrowserActions` — click, fill, type, upload, scroll, screenshot... |
| `tools.py` | `TOOL_SPECS` + `BrowserToolbox` dispatcher for the agent layer |
| `login.py` | Headed manual login helper that saves the browser session |

## Browser installation

Docker installs full Chrome for Testing and launches it with `--headless=new`.
`CHROME_FOR_TESTING_VERSION` pins the image's browser version. Set
`CHROME_PROVIDER=playwright` at build time to use full Playwright Chromium.
Rebuild the browser layer to pick up a newer Stable release when using the
default version. [Chrome for Testing release documentation](https://developer.chrome.com/docs/automation-and-testing/download-test-binaries)

On Linux x86-64 or ARM64, the installer uses `unzip` and the Chrome runtime
libraries. It downloads the full build and supplies its path to the command
after `--`. Use `--version` to pin a specific build and `--destination` to
choose the install path.

```bash
python3 scripts/install_browser.py -- uv run uvicorn ultron.backend.app:app --host 127.0.0.1
```

Standard Google Chrome can be selected with `ULTRON_BROWSER_CHANNEL=chrome`.
An installed or extracted executable can also be selected with
`ULTRON_BROWSER_EXECUTABLE`. Without either override outside Docker, install
full Chromium with `uv run playwright install --no-shell chromium`. Use a
separate `ULTRON_BROWSER_PROFILE` when comparing browser builds to avoid using
a profile created by a newer browser with an older one.

## Manual authentication

From the dashboard, call `POST /browser/takeover` and use the live view to log
in on sites that permit it. Takeover stops the agent and keeps its exact
browser session. For a local desktop session, stop the API browser before
opening the same profile with the login helper.

```bash
# opens every domain from whitelist.json in a visible browser
uv run python -m ultron.browser.login

# open a specific site
uv run python -m ultron.browser.login https://wellfound.com/
```

After signing in, press Enter to shut down the login browser. The persistent
profile holds session data until the website expires or revokes it. Ultron
restricts profile directory permissions to the owner on POSIX. Keep the Docker
volume private and treat optional storage-state exports as credentials.

For Google API access, authorize in the system browser using Google's OAuth
2.0 flow. An API integration should request the narrow scopes it needs, store
refresh tokens in a server-side secret store, and refresh them through Google's
token endpoint. Ultron currently has a Zoho mail provider. Google Accounts
redirects surface `authentication_required`; the dashboard blocks input on
that sign-in page. [Google OAuth for installed apps](https://developers.google.com/identity/protocols/oauth2/native-app)

## Verification challenges and job discovery

The dashboard can poll `GET /browser/status` for `bot_challenge.detected` and
the provider and reason fields. Automated browser actions pause on the
challenged tab. Opening an unrelated site can continue in a new tab, and
`intervention_tabs` lists paused background tabs for the dashboard. When the
site permits a user to continue, take over and wait until status clears before
resuming automation on that site. Indeed HTTP 403 and 429 responses on
main-page navigation also trigger the pause.

Indeed restricts automated access and applications under its site rules.
Use job-alert email or authorized Indeed integrations and link users to the
employer's application page. Ultron already has Greenhouse discovery and Zoho
mail tools. Lever and Ashby publish job listings through documented APIs, and
companies may offer their own feeds. [Indeed site rules](https://www.indeed.com/legal) · [Indeed developer agreement](https://docs.indeed.com/legal-terms/developer-agreement) · [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html#list-jobs) · [Lever Postings API](https://github.com/lever/postings-api) · [Ashby Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api)

## Live view and screenshots

Compatible viewport JPEG clients on `/browser/live` share a single
`Page.startScreencast` session for the active page. The worker keeps at most
four queued CDP events, publishes the most recent JPEG once, and sends
`Page.screencastFrameAck` for the frames it consumes or discards. Each
WebSocket holds at most one pending image and obeys its requested FPS ceiling.
The latest image is available when another viewer joins a static page.
Input uses Playwright independently of image sends.

The last compatible viewer stops the cast and detaches its CDP session.
Changing tabs clears queued images and attaches to the new tab. Open
WebSockets can wait through an explicit stop and rebind after restart. Full-page,
PNG, and a conflicting JPEG quality request use screenshot capture. The MJPEG
endpoint and explicit browser or agent screenshots retain their existing
formats and controls.

The dashboard's Remote Browser defaults to 2 FPS at 40% JPEG quality, and the
Command Center shows a 1 FPS live preview only while the agent is running to
limit browser and network overhead.

## Use the engine directly

```python
import asyncio

from ultron.browser import BrowserActions, BrowserManager


async def main():
    async with BrowserManager() as manager:  # headless by default
        actions = BrowserActions(manager)

        await actions.navigate("https://www.greenhouse.io/")
        snapshot = await actions.snapshot()  # refs like f0e12
        print(snapshot.to_text())
        await actions.screenshot(full_page=True)


asyncio.run(main())
```

Set `BrowserConfig(headless=False)` while developing to watch the run.

## Give the tools to an agent

`tools.py` is framework-agnostic. `TOOL_SPECS` is OpenAI function-calling
schema; `BrowserToolbox.call()` never raises — it returns
`{"ok": false, "error": ...}` so the agent can recover.

```python
from ultron.browser import BrowserActions, BrowserManager, BrowserToolbox

async with BrowserManager() as manager:
    toolbox = BrowserToolbox(BrowserActions(manager))

    specs = toolbox.specs()  # pass to your model's tool list
    result = await toolbox.call("browser_open", {"url": "https://www.greenhouse.io/"})
    result = await toolbox.call("browser_snapshot", {})
    result = await toolbox.call("browser_click", {"ref": "f0e12"})
```

`as_openai_tools()` returns the same schema wrapped as
`{"type": "function", "function": {...}}`.

### Tools

| Tool | What it does |
| --- | --- |
| `browser_status` | URL, title, tabs, profile, downloads |
| `browser_open` | Navigate (whitelist enforced) |
| `browser_snapshot` | Interactive elements + refs, optional ARIA/text |
| `browser_find` | Search elements/text on the page |
| `browser_click` | Click by ref / selector / label / role / text |
| `browser_type` | Click and type key-by-key (autocomplete) |
| `browser_fill` | Set an input value directly |
| `browser_fill_form` | Fill many fields in one call |
| `browser_press` | Enter, Tab, Escape, Control+A, ... |
| `browser_select` | Choose a `<select>` option |
| `browser_check` | Check/uncheck checkbox or radio |
| `browser_hover` | Reveal menus/tooltips |
| `browser_scroll` | Scroll page or element into view |
| `browser_screenshot` | Save PNG of page or element |
| `browser_upload` | Attach files via input or file-chooser button |
| `browser_wait` | Wait for seconds/selector/text |
| `browser_extract_text` | Read visible text |
| `browser_links` | List links |
| `browser_html` | Read raw HTML |
| `browser_back` / `forward` / `reload` | History |
| `browser_tabs` | List/new/switch/close tabs |
| `browser_eval` | Run JS (escape hatch) |
| `browser_downloads` | List downloaded files |

## How refs work

`browser_snapshot` walks the main document and every iframe, tags visible
interactive elements with `data-ultron-ref`, and returns refs like `f0e12`
(frame 0, element 12). `click`/`fill`/`type`/`upload` accept those refs, so the
agent does not need to invent selectors. Refs are re-created on every snapshot;
call `browser_snapshot` again after the page changes.

Selectors and labels fall back to iframes automatically, which helps with
embedded application forms (Greenhouse/Lever inside a portal).

## Safety: domain whitelist

`whitelist.json` lists allowed portals. Any other `browser_open`/new-tab URL is
rejected with `NavigationBlockedError`. Subdomains are allowed (so
`in.indeed.com` and `secure.indeed.com` both work for an `indeed.com` entry).

To allow another site permanently, edit `whitelist.json`; at runtime call
`manager.allow_domain("example.com")`.

## Configuration

Environment variables (all optional):

| Variable | Default |
| --- | --- |
| `ULTRON_BROWSER_HEADLESS` | `true` |
| `ULTRON_BROWSER_PROFILE` | `~/.ultron/browser_profile` |
| `ULTRON_BROWSER_CHANNEL` | Full Playwright `chromium` when no executable is selected |
| `ULTRON_BROWSER_EXECUTABLE` | Optional override. Docker selects Chrome for Testing by default. |
| `ULTRON_BROWSER_SLOW_MO` | `0` |
| `ULTRON_BROWSER_VIEWPORT` | `1440x900` |
| `ULTRON_BROWSER_LOCALE` | `en-IN` |
| `ULTRON_BROWSER_TIMEZONE` | `Asia/Kolkata` |
| `ULTRON_BROWSER_WHITELIST` | package `whitelist.json` |
| `ULTRON_BROWSER_ENFORCE_WHITELIST` | `true` |
| `ULTRON_BROWSER_SCREENSHOTS` | `~/.ultron/screenshots` |
| `ULTRON_BROWSER_DOWNLOADS` | `~/.ultron/downloads` |
| `ULTRON_BROWSER_ACCEPT_DIALOGS` | `true` |

## Verification and limitations

```bash
uv run --with pytest python -m pytest
ULTRON_TEST_CHROME=/path/to/chrome uv run --with pytest python -m pytest tests/test_browser_live.py
```

- Run one API worker or CLI browser process per profile. After a browser
  disconnect, the next request that needs a browser can relaunch it with the
  stored profile. In-flight commands report the error and are not replayed.
- Dashboard delivery is bounded at the server and can skip intermediate frames.
  Screen updates depend on Chromium changing the viewport. Browser status
  provides challenge reporting separately from the binary frame stream.
- Detection uses known document and iframe signals and the Indeed responses
  described above. The live tests use local fixtures and scratch profiles.
  Production Google sign-in and Indeed challenge flows require separate
  authorization and have not been verified.
- `ULTRON_BROWSER_STEALTH` is retired. Browser selection affects rendering and
  deployment. Site access follows each site's authorization rules.
