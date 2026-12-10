"""Pydantic request/response models for the backend API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class JobCreate(BaseModel):
    title: str = Field(min_length=1)
    company: str | None = None
    job_description: str | None = None
    location: str | None = None
    job_url: str = Field(min_length=1)
    job_source: str | None = None
    status: str = "discovered"


class JobUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    company: str | None = None
    job_description: str | None = None
    location: str | None = None
    job_url: str | None = Field(default=None, min_length=1)
    job_source: str | None = None
    status: str | None = None


class ApplicationCreate(BaseModel):
    job_id: int = Field(gt=0)
    status: str = "Applied"
    resume_modified: bool = False
    summary_of_resume_change: str | None = ""


class ApplicationUpdate(BaseModel):
    job_id: int | None = Field(default=None, gt=0)
    status: str | None = None
    resume_modified: bool | None = None
    summary_of_resume_change: str | None = None


class AgentRunRequest(BaseModel):
    prompt: str | None = None
    sites: list[str] | None = None
    limit: int | None = Field(default=None, ge=0)
    close_browser_on_finish: bool = False


class AgentPromptRequest(BaseModel):
    prompt: str = Field(min_length=1)
    close_browser_on_finish: bool = False


class BrowserActionRequest(BaseModel):
    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


class BrowserInputRequest(BaseModel):
    action: Literal[
        "move",
        "down",
        "up",
        "click",
        "dblclick",
        "drag",
        "wheel",
        "key",
        "keydown",
        "keyup",
        "type",
    ]
    x: float | None = None
    y: float | None = None
    start_x: float | None = None
    start_y: float | None = None
    button: Literal["left", "middle", "right"] = "left"
    click_count: int = Field(default=1, ge=1, le=3)
    delta_x: float = 0.0
    delta_y: float = 0.0
    key: str | None = None
    text: str | None = None


class ConfigFileWriteRequest(BaseModel):
    content: Any


class FetchingRunRequest(BaseModel):
    sources: list[str] | None = None
    save_to_db: bool = True
    include_jobs: bool = False
