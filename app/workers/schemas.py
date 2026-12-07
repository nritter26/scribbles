from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class WorkerRegister(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100)
    platform: str
    architecture: str
    runtime: str
    agent_version: str | None = None
    max_concurrent_jobs: int = Field(default=1, ge=1, le=64)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkerResponse(BaseModel):
    worker_id: str
    platform: str
    architecture: str
    runtime: str
    last_seen_at: datetime
    max_concurrent_jobs: int = 1


class WorkerListItem(BaseModel):
    worker_id: str
    platform: str
    architecture: str
    runtime: str
    agent_version: str | None = None
    max_concurrent_jobs: int = 1
    capabilities: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    last_seen_at: datetime
    status: str


class WorkerDetailResponse(WorkerListItem):
    updated_at: datetime


class JobFailure(BaseModel):
    error: str = Field(max_length=4000)


class MetricPoint(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    step: int = Field(ge=0)
    value: float


class MetricBatch(BaseModel):
    metrics: list[MetricPoint] = Field(min_length=1, max_length=500)
