from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    SUBMITTING = "SUBMITTING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"



class FakeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["fake"]
    steps: int = Field(default=100, ge=1, le=10_000)
    delay_s: float = Field(default=0.1, ge=0, le=5)


class GpuDemoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["gpu_demo"]
    epochs: int = Field(default=6, ge=1, le=50)
    batch_size: int = Field(default=256, ge=1, le=512)
    steps_per_epoch: int = Field(default=500, ge=1, le=5000)


class MnistMlpConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["mnist_mlp"]
    epochs: int = Field(default=5, ge=1, le=50)
    batch_size: int = Field(default=64, ge=1, le=512)
    learning_rate: float = Field(default=1e-3, gt=0, le=1.0)
    hidden_size: int = Field(default=128, ge=1, le=3072)


JobConfig = Annotated[
    FakeConfig | GpuDemoConfig | MnistMlpConfig,
    Field(discriminator="type"),
]


class ExecutionTarget(StrEnum):
    WORKER = "worker"
    KUBERNETES = "kubernetes"


class JobRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platforms: list[str] | None = None
    architectures: list[str] | None = None
    accelerator: Literal["cpu", "cuda"] = "cpu"
    min_memory_mb: int = Field(default=0, ge=0)


class JobCreate(BaseModel):
    config: JobConfig
    execution_target: ExecutionTarget | None = None
    requirements: JobRequirements = Field(default_factory=JobRequirements)

class JobResponse(BaseModel):
    job_id: int
    job_status: JobStatus
    config: dict
    requirements: dict = Field(default_factory=dict)
    error: str | None = None
    mlflow_run_id: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    updated_at: datetime | None = None
    finished_at: datetime | None = None
    execution_target: ExecutionTarget = ExecutionTarget.WORKER
    requirements: dict = Field(default_factory=dict)


class ExecutionTarget(StrEnum):
    WORKER = "worker"
    KUBERNETES = "kubernetes"


class JobRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platforms: list[str] | None = None
    architectures: list[str] | None = None
    accelerator: Literal["cpu", "cuda"] | None = None
    min_memory_mb: int = Field(default=0, ge=0)


class MetricResponse(BaseModel):
    metric_id: int
    key: str
    step: int
    ts: datetime
    value: float
