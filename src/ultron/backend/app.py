"""FastAPI application entry point.

Run with::

    uv run uvicorn ultron.backend.app:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

try:  # Load the project .env when present; real environment values win.
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # noqa: BLE001 - dotenv is optional at runtime
    pass

from .api.main import router as api_router  # noqa: E402


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from .agent_controller import agent_controller
    from .logging_config import (
        close_agent_activity_logging,
        configure_agent_activity_logging,
    )

    configure_agent_activity_logging()
    try:
        if os.getenv("ULTRON_AUTOSTART_AGENT", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }:
            agent_controller.start_loop()

        yield
    finally:
        try:
            await agent_controller.stop(close_browser=True)
        except Exception:  # noqa: BLE001 - best effort shutdown
            pass
        finally:
            close_agent_activity_logging()


app = FastAPI(
    title="Ultron API",
    description=(
        "Control the Ultron agent, inspect its browser, take over the browser, "
        "and read/write the job and application database."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

_origins = [
    origin.strip()
    for origin in os.getenv(
        "ULTRON_CORS_ORIGINS",
        ",".join(
            [
                "http://localhost:3000",
                "http://127.0.0.1:3000",
                "http://localhost:5173",
                "http://127.0.0.1:5173",
            ]
        ),
    ).split(",")
    if origin.strip()
]
if _origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(api_router)


@app.exception_handler(OperationalError)
async def database_unavailable(_request: Request, exc: OperationalError) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "Database is unavailable or not initialized. "
                "Run `uv run python scripts/init.py` first."
            ),
            "error": str(exc.orig) if exc.orig is not None else str(exc),
        },
    )


@app.get("/", tags=["system"])
def root() -> dict:
    return {
        "name": "Ultron API",
        "version": "0.1.0",
        "docs": "/docs",
        "openapi": "/openapi.json",
    }


@app.get("/health", tags=["system"])
def health() -> dict:
    return {"status": "ok", "service": "ultron"}


@app.post("/health", tags=["system"], include_in_schema=False)
def health_post() -> dict:
    return {"status": "ok", "service": "ultron"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "ultron.backend.app:app",
        host=os.getenv("ULTRON_API_HOST", "127.0.0.1"),
        port=int(os.getenv("ULTRON_API_PORT", "8000")),
        reload=False,
    )
