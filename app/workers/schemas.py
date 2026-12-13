from datetime import datetime

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class WorkerHeartbeat(BaseModel):
    available_memory_mb: int = Field(ge=0)
    available_vram_mb: int | None = Field(default=None, ge=0)


class WorkerRegister(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100)
    platform: str
    architecture: str
    runtime: str
    agent_version: str | None = None
    max_concurrent_jobs: int = Field(default=1, ge=1, le=64)
    available_memory_mb: int = Field(default=0, ge=0)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkerResponse(BaseModel):
    worker_id: str
    platform: str
    architecture: str
    runtime: str
    last_seen_at: datetime
    max_concurrent_jobs: int = 1
    available_memory_mb: int = 0


class WorkerListItem(BaseModel):
    worker_id: str
    platform: str
    architecture: str
    runtime: str
    agent_version: str | None = None
    max_concurrent_jobs: int = 1
    available_memory_mb: int = 0
    capabilities: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    last_seen_at: datetime
    status: str


class WorkerDetailResponse(WorkerListItem):
    updated_at: datetime


class WorkerCapacityResponse(BaseModel):
    worker_id: str
    platform: str
    architecture: str
    runtime: str

    status: str
    last_seen_at: datetime
    resource_reported_at: datetime | None = None

    running_jobs: int
    max_concurrent_jobs: int
    available_job_slots: int

    total_memory_mb: int | None = None
    reported_available_memory_mb: int
    reserved_memory_mb: int
    schedulable_memory_mb: int | None = None

    reported_available_vram_mb: int | None = None
    reserved_vram_mb: int
    schedulable_vram_mb: int | None = None

    supported_job_types: list[str] = Field(default_factory=list)
    accelerators: list[str] = Field(default_factory=list)


class JobFailure(BaseModel):
    error: str = Field(max_length=4000)


class MetricPoint(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    step: int = Field(ge=0)
    value: float


class MetricBatch(BaseModel):
    metrics: list[MetricPoint] = Field(min_length=1, max_length=500)


class DatasetFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class DatasetReport(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
    )

    name: str = Field(min_length=1, max_length=255)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    source_type: str = Field(min_length=1, max_length=100)
    source: str = Field(min_length=1, max_length=10000)

    dataset_schema: str | None = Field(
        default=None,
        alias="schema",
    )

    dataset_profile: str | None = Field(
        default=None,
        alias="profile",
    )

    context: Literal["training", "evaluation"]

    files: list[DatasetFile] = Field(
        min_length=1,
        max_length=20,
    )


class ArtifactUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    artifact_type: Literal["model", "checkpoint", "output", "other"]
    content_type: str = Field(
        default="application/octet-stream",
        min_length=1,
        max_length=255,
    )
    size_bytes: int = Field(ge=0, le=5 * 1024 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if (
            value in {".", ".."}
            or "/" in value
            or "\\" in value
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise ValueError("name must be a filename, not a path")
        return value

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, value: str) -> str:
        if "\r" in value or "\n" in value:
            raise ValueError("invalid content type")
        return value
