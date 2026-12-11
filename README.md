# Ultron
what I taught :
Ultorn is a self-hosted, agentic job fetching and applying system

direction when I’m building:
IDK what will happen

## Backend API

Initialize local data once, then run the API:

```bash
uv run python scripts/init.py
uv run uvicorn ultron.backend.app:app --host 127.0.0.1 --port 8000
```

Interactive docs are at `http://127.0.0.1:8000/docs`.

Main endpoint groups:

- `/agent` — run/start the discovery loop, run a prompt, inspect status, stop/reset.
- `/system` — health, aggregate status, paths/versions, preferences.
- `/db` — jobs and applications CRUD, queue status/flush, table counts.
- `/browser` — start/stop/restart, status, snapshot, tabs, generic actions,
  PNG screenshot, MJPEG stream, WebSocket live view, and browser provider
  selection at `/browser/config`.
- `POST /resumes/upload` — upload a PDF, Markdown, text, or LaTeX resume;
  files are stored in `~/.ultron/data/resumes/original/` and are available to
  the facts engine.

`POST /browser/takeover` stops the agent but leaves its browser open. You can
then inspect `/browser/screenshot` (or `/browser/stream`) and drive the same tab
with `/browser/click`, `/browser/fill`, `/browser/type`, `/browser/press`,
`/browser/navigate`, `/browser/eval`, or any tool through
`/browser/actions/{tool_name}`.
The dashboard can read `/browser/status` for verification or sign-in
interventions. Viewport JPEG clients with matching quality settings share a CDP
screencast on `/browser/live`. See the [browser architecture and authentication
guide](src/ultron/browser/README.md).

## Docker

Build the image and start the API container:

```bash
docker compose build
docker compose up -d
curl http://127.0.0.1:8000/health
```

Docker Compose passes variables from `.env` when that file exists, and the
named `ultron-data` volume preserves the database, preferences, browser profile,
downloads, and resume files across container runs. The image includes Python
3.13, Playwright Chromium, and Chrome for Testing, so the browser provider can
be changed at runtime from the dashboard. Chrome runs with modern headless mode
and no published debugging port. Set `CHROME_FOR_TESTING_VERSION` to pin Chrome
for Testing, or `CHROME_PROVIDER=playwright` to select Playwright Chromium as
the initial provider.
The image also attempts to include Tectonic. If the Tectonic
download is unavailable during the image build, initialization can install it
into the persistent data volume later. The API does not start the agent unless
you call `POST /agent/run`; set `ULTRON_AUTOSTART_AGENT=1` in `.env` to start it
when the API container starts.

To run one agent loop and exit when it finishes:

```bash
docker compose run --rm ultron run
```

For a scheduled one-shot run, edit `scripts/docker_scheduled_run.sh`'s
environment as needed, then add a cron entry on the server. Replace the paths
and schedule with your choices:

```cron
0 9 * * 1-5 /absolute/path/to/Ultron/scripts/docker_scheduled_run.sh >> /absolute/path/to/ultron-scheduled.log 2>&1
```

The script builds the image and runs the one-shot mode using the same persistent
volume. Avoid overlapping a scheduled run with another agent using the same
browser profile. The API port is bound to localhost; place a trusted reverse
proxy in front of it if remote access is needed.
