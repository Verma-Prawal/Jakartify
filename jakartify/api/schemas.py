from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class JobCreated(BaseModel):
    id: str
    status: str


class JobSummary(BaseModel):
    id: str
    status: str
    source_kind: str
    source_name: str
    provider: str
    created_at: str
    updated_at: str
    error: str | None = None
    outcome: str | None = None


class JobDetail(JobSummary):
    options: dict[str, Any]
    report: dict[str, Any] | None = None


class Event(BaseModel):
    id: int
    ts: str
    stage: str
    level: str
    message: str


class FileChange(BaseModel):
    path: str
    kind: str
    status: str
    llm_used: bool
    rules: list[str]
    notes: list[str]


class FileDiff(BaseModel):
    path: str
    original: str | None
    migrated: str | None
    diff: str


class SampleInfo(BaseModel):
    name: str
    description: str


class ProviderInfo(BaseModel):
    id: str
    label: str
    available: bool
