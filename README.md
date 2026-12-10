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
  PNG screenshot, MJPEG stream, and WebSocket live view.

`POST /browser/takeover` stops the agent but leaves its browser open. You can
then inspect `/browser/screenshot` (or `/browser/stream`) and drive the same tab
with `/browser/click`, `/browser/fill`, `/browser/type`, `/browser/press`,
`/browser/navigate`, `/browser/eval`, or any tool through
`/browser/actions/{tool_name}`.

## User Dashboard (Next.js)

Start the FastAPI backend first (`http://127.0.0.1:8000`), then start the Next.js dashboard in `dashboard/`:

```bash
cd dashboard
npm install
npm run dev
```

Open `http://127.0.0.1:3000` (CORS is pre-configured in `ultron.backend.app` for `localhost:3000` and `127.0.0.1:3000`). Set `NEXT_PUBLIC_ULTRON_API_URL` or edit the API URL directly in the dashboard's top bar if the backend runs on a different host/port.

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
3.13, Playwright Chromium, and attempts to include Tectonic; if the Tectonic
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
