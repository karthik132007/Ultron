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
- `/system` — health, aggregate status, paths/versions, preferences, and recent
  agent logs (`GET /system/logs`).
- `/db` — jobs and applications CRUD, queue status/flush, table counts.
- `/browser` — start/stop/restart, status, snapshot, tabs, generic actions,
  PNG screenshot, MJPEG stream, WebSocket live view, and browser provider
  selection at `/browser/config`.
- `POST /resumes/upload` — upload a PDF, Markdown, text, or LaTeX resume;
  files are stored in `~/.ultron/data/resumes/original/` and are available to
  the facts engine.
- Candidate details are stored in `~/.ultron/facts/about.json` (created from
  the blank template during initialization). Keep a PDF and matching `.tex`
  source in `~/.ultron/data/resumes/original/`: Ultron extracts readable PDF
  text when possible and reads LaTeX source directly. The PDF path is available
  for browser uploads; the dashboard's **About** and **Resume Upload** tabs
  edit the profile and upload either format.

Long-running agent tasks summarize older conversation history in a separate
model call at approximately 700,000 tokens, then retain a recent window of
approximately 128,000 tokens. The bounded summary input carries forward the
original task and recent history without sending the entire run history on
every model request.

`POST /browser/takeover` stops the agent but leaves its browser open. You can
then inspect `/browser/screenshot` (or `/browser/stream`) and drive the same tab
with `/browser/click`, `/browser/fill`, `/browser/type`, `/browser/press`,
`/browser/navigate`, `/browser/eval`, or any tool through
`/browser/actions/{tool_name}`.
The dashboard can read `/browser/status` for verification or sign-in
interventions. Viewport JPEG clients with matching quality settings share a CDP
screencast on `/browser/live`. See the [browser architecture and authentication
guide](src/ultron/browser/README.md).

Sanitized agent lifecycle and tool progress events are appended to
`~/.ultron/logs/agent.jsonl`, rotated at 2 MiB with three backups, and available
from the dashboard's **System & Logs** page. Prompts, tool inputs, and tool
outputs are not written to this activity log. Long-running tool calls emit a
sanitized `tool_running` heartbeat every 30 seconds until they complete or fail.

## Docker

Set the host data directory in `.env` before the first start:

```bash
cp .env.example .env
# edit ULTRON_DATA_DIR, for example ULTRON_DATA_DIR=/home/kk/.ultron
docker compose build
docker compose up -d
curl http://127.0.0.1:8000/health
```

`ULTRON_DATA_DIR` is required and is bind-mounted at the container's
`/root/.ultron`, so resumes, facts, logs, the database and the browser profile
are directly visible on the host. Compose stops with a clear error when it is
unset instead of falling back to an empty `/root/.ultron` profile, which is what
bare `sudo docker compose` used to select. The host `.env` value is only the
bind-mount source; Compose explicitly sets `ULTRON_DATA_DIR=/root/.ultron`
inside the container so application paths resolve to the mount target rather
than mistakenly treating the host path as a container path. The image includes
Python 3.13,
Playwright Chromium, and Chrome for Testing, so the browser provider can be
changed at runtime from the dashboard. Chrome runs with
modern headless mode and no published debugging port. Set
`CHROME_FOR_TESTING_VERSION` to pin Chrome for Testing, or
`CHROME_PROVIDER=playwright` to select Playwright Chromium as the initial
provider.

To migrate data from an earlier release's Docker-managed `ultron-data` volume,
run these commands before recreating the service with this Compose file. The
backup keeps existing host data safe; the old Docker volume remains available
until you remove it explicitly.

```bash
docker compose stop ultron
if [ -d "$HOME/.ultron" ]; then
  mkdir -p "$HOME/.ultron.host-backup"
  cp -an "$HOME/.ultron/." "$HOME/.ultron.host-backup/"
fi
mkdir -p "$HOME/.ultron"
docker compose cp ultron:/root/.ultron/. "$HOME/.ultron/"
```

The old named volume is not automatically deleted. Keep it until you have
verified that the migrated database, settings, browser profile, and resume
files are present under the host `~/.ultron`, then set `ULTRON_DATA_DIR` to that
directory in `.env` before recreating the service.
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
