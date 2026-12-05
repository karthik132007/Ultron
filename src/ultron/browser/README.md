# Ultron browser engine

Playwright-based browser automation for the job-application agent. It owns a
real Chromium session, keeps the login profile on disk, and exposes small,
LLM-friendly actions (open, snapshot, click, type, upload, screenshot, tabs...).

The reasoning/agent layer is intentionally **not** part of this package. Wire
the tool specs and dispatcher below into whatever agent loop you build.

## Layout

| File | Purpose |
| --- | --- |
| `config.py` | `BrowserConfig` — profile path, timeouts, viewport, env overrides |
| `manager.py` | `BrowserManager` — launches/owns the persistent context and tabs |
| `security.py` | `DomainWhitelist` — blocks navigation outside `whitelist.json` |
| `perception.py` | Page snapshot: interactive elements with stable refs, ARIA tree, text |
| `actions.py` | `BrowserActions` — click, fill, type, upload, scroll, screenshot... |
| `tools.py` | `TOOL_SPECS` + `BrowserToolbox` dispatcher for the agent layer |
| `login.py` | One-time manual login helper that saves cookies/passwords |

## 1. Log in once (persistent profile)

```bash
# opens every domain from whitelist.json in a visible browser
uv run python -m ultron.browser.login

# or specific sites
uv run python -m ultron.browser.login https://in.indeed.com/ https://wellfound.com/
```

Log in normally, then press Enter in the terminal. The profile is stored at
`~/.ultron/browser_profile` by default. Every later headless run reuses it, so
the agent starts already logged in.

Use Chrome instead of bundled Chromium if a site rejects Chromium (Google
login is the common case):

```bash
uv run python -m ultron.browser.login --channel chrome
```

## 2. Use the engine directly

```python
import asyncio

from ultron.browser import BrowserActions, BrowserManager


async def main():
    async with BrowserManager() as manager:  # headless by default
        actions = BrowserActions(manager)

        await actions.navigate("https://in.indeed.com/")
        snapshot = await actions.snapshot()  # refs like f0e12
        print(snapshot.to_text())

        await actions.type_text("python developer", selector="input[type=search]")
        await actions.press("Enter")

        snapshot = await actions.snapshot()
        job = next(e for e in snapshot.elements if "apply" in e.name.lower())
        await actions.click(ref=job.ref)

        await actions.upload_files(
            ["/home/me/resume.pdf"],
            selector='input[type="file"]',
        )
        await actions.screenshot(full_page=True)


asyncio.run(main())
```

Set `BrowserConfig(headless=False)` while developing to watch the run.

## 3. Give the tools to an agent

`tools.py` is framework-agnostic. `TOOL_SPECS` is OpenAI function-calling
schema; `BrowserToolbox.call()` never raises — it returns
`{"ok": false, "error": ...}` so the agent can recover.

```python
from ultron.browser import BrowserActions, BrowserManager, BrowserToolbox

async with BrowserManager() as manager:
    toolbox = BrowserToolbox(BrowserActions(manager))

    specs = toolbox.specs()  # pass to your model's tool list
    result = await toolbox.call("browser_open", {"url": "https://in.indeed.com/"})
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
| `ULTRON_BROWSER_CHANNEL` | none (`chrome` to use installed Chrome) |
| `ULTRON_BROWSER_EXECUTABLE` | none |
| `ULTRON_BROWSER_SLOW_MO` | `0` |
| `ULTRON_BROWSER_VIEWPORT` | `1440x900` |
| `ULTRON_BROWSER_LOCALE` | `en-IN` |
| `ULTRON_BROWSER_TIMEZONE` | `Asia/Kolkata` |
| `ULTRON_BROWSER_WHITELIST` | package `whitelist.json` |
| `ULTRON_BROWSER_ENFORCE_WHITELIST` | `true` |
| `ULTRON_BROWSER_SCREENSHOTS` | `~/.ultron/screenshots` |
| `ULTRON_BROWSER_DOWNLOADS` | `~/.ultron/downloads` |
| `ULTRON_BROWSER_ACCEPT_DIALOGS` | `true` |
| `ULTRON_BROWSER_STEALTH` | `true` |

## Notes

- Only one process can use a persistent profile at a time. If launch fails,
  close other Ultron/login runs.
- Downloads are saved to `~/.ultron/downloads`; screenshots default to
  `~/.ultron/screenshots`.
- `browser_upload` accepts absolute server paths. Upload the same resume file
  the agent used to fill the form.
- Prefer refs from a fresh snapshot over long CSS selectors; portals change
  their DOM often.
- The login helper bypasses the whitelist so you can log in anywhere; add the
  site to `whitelist.json` before letting the agent navigate there.
- Some portals block headless Chromium. If a flow works when you watch it but
  fails headless, run with `ULTRON_BROWSER_HEADLESS=false` (or under
  `xvfb-run`) and/or use `ULTRON_BROWSER_CHANNEL=chrome`.
- If Chromium is missing after an update: `uv run playwright install chromium`.
