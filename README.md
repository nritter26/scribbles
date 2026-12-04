# Mallard Cloud
### Platform Overview & Technical Specification

**Project:** Mallard Cloud  
**Category:** Self-hosted Compute & GPU Job Orchestration Platform  
**Status:** Early Development / Working Prototype  
**Architecture:** Hybrid Kubernetes + Heterogeneous Compute Workers

---

## 1. Overview

Mallard Cloud is a self-hosted compute platform designed to manage and execute workloads across heterogeneous personal server infrastructure.

Its initial focus is GPU-based machine learning workloads, using Kubernetes to schedule and execute jobs on available hardware.

The platform is progressively expanding beyond Kubernetes-managed workloads toward a unified compute environment capable of managing Linux servers, mini PCs, and Android devices as independent compute workers.

The platform aims to provide an educational and extensible alternative to understanding cloud infrastructure by implementing its own job management, scheduling, resource management, worker coordination, and observability capabilities.

The long-term vision is to create an AWS-inspired private compute platform that makes efficient use of available homelab hardware, regardless of operating system, architecture, or execution environment.

**Core architectural principle:**

Mallard Cloud owns the control plane and worker coordination layer. Individual workers are not required to share the same operating system, container runtime, or execution technology.

## 2. Core Architecture

The evolving architecture consists of the following components:

| Component | Technology | Responsibility |
|---|---|---|
| API Server | Python, FastAPI | Accepts job requests and exposes platform information |
| Database | PostgreSQL | Stores jobs, workers, configurations, assignments, and lifecycle timestamps |
| Job Dispatcher | Python | Claims queued jobs and coordinates workload submission |
| Job Reconciler | Python | Reconciles workload execution state with PostgreSQL |
| Kubernetes Orchestrator | Kubernetes / K3s | Manages containerized workloads |
| GPU Workers | NVIDIA GPU, PyTorch | Execute GPU-based machine learning workloads |
| Worker Registry | PostgreSQL, FastAPI | Maintains worker identities, capabilities, and heartbeat information |
| Worker Agent | Go (planned) | Communicates with Mallard Cloud and executes assigned workloads |
| Observability | Prometheus, Grafana | Collects infrastructure, worker, and workload metrics |

### Execution Architecture

The platform is evolving toward a hybrid execution model:

```text
                     Client
                       |
                       v
                 FastAPI Server
                       |
                       v
                  PostgreSQL
                 +---------+
                 | Jobs    |
                 | Workers |
                 +---------+
                       |
                       v
                Job Dispatcher
                       |
                Worker Selection
                       |
          +------------+------------+
          |            |            |
          v            v            v
      Kubernetes    Linux       Android
      Execution     Workers     Workers
          |            |            |
      GPU Jobs     Native Jobs  Termux Jobs
          |            |            |
          +------------+------------+
                       |
                       v
                Result Collector
                       |
                 PostgreSQL
                       |
                       v
                    MLflow
```

Kubernetes remains an important execution backend, but it is no longer intended to define the boundaries of the entire compute platform.

## 3. Job Management

The platform uses an asynchronous job-submission model.

Clients submit jobs through the REST API. Jobs are initially persisted in PostgreSQL with a `QUEUED` status.

A background dispatcher periodically checks the queue and claims eligible jobs.

Depending on the workload type and worker assignment, jobs will eventually be dispatched to either Kubernetes or a native worker agent.

### Job Lifecycle

```text
QUEUED
   |
   v
SUBMITTING
   |
   v
RUNNING
   |
   +-----------> SUCCEEDED
   |
   +-----------> FAILED

QUEUED / SUBMITTING / RUNNING
   |
   +-----------> CANCELLED
```

### Supported Job Types

The current submission service supports:

- `gpu_demo` — GPU training demonstration using PyTorch.

Additional configurations are defined in the API schemas:

- `fake`
- `mnist_mlp`

However, the submission service currently only allows `gpu_demo`. The other workload types require further integration before they can be submitted through the platform.

### Job Information

Each job record contains:

- Job ID
- Job status
- Job configuration (JSONB)
- Error information
- MLflow run ID
- Assigned worker ID (nullable)
- Assignment timestamp (nullable)
- Creation timestamp
- Start timestamp
- Completion timestamp
- Last update timestamp

All timestamps use PostgreSQL `TIMESTAMPTZ`.

### Job Configuration

Workload configuration is validated through Pydantic models using a discriminated union based on the `type` field.

This allows different workloads to have their own configuration requirements without introducing an entirely separate job submission API.

## 4. Concurrency and Queue Management

Mallard Cloud previously enforced a single-active-job restriction across the entire platform.

This restriction has been removed to support concurrent execution and future multi-worker scheduling.

### Previous Architecture

The previous implementation used:

- PostgreSQL transaction-level advisory locking.
- Row-level locking.
- A unique partial index preventing multiple active jobs.

The database enforced a maximum of one job in the `SUBMITTING` or `RUNNING` state.

### Current Architecture

The global execution restriction has been removed.

Job claiming uses PostgreSQL row-level locking with:

```sql
SELECT job_id
FROM jobs
WHERE job_status = 'QUEUED'
ORDER BY created_at, job_id
LIMIT 1
FOR UPDATE SKIP LOCKED;
```

This allows multiple dispatchers to claim different queued jobs without waiting on jobs already claimed by other transactions.

The claim operation updates the selected job to `SUBMITTING`.

### Concurrency Model

```text
                 PostgreSQL
                      |
                   Job Queue
                      |
          +-----------+-----------+
          |           |           |
        Job 101     Job 102     Job 103
          |           |           |
      Dispatcher A Dispatcher B Dispatcher C
          |           |           |
          v           v           v
       Worker A    Worker B    Worker C
```

The database no longer imposes a global single-job restriction.

Actual execution concurrency will be controlled through worker availability, resource capacity, and scheduling policies.

**Important distinction:** Concurrent job claiming is implemented at the database level. Full resource-aware, multi-worker scheduling remains under development.

## 5. Worker Management

Worker management introduces an abstraction between the Mallard Cloud control plane and the machines executing workloads.

A worker is an independently registered compute resource capable of accepting compatible workloads.

Workers do not need to run Kubernetes or Docker.

### Worker Architecture

```text
                 Mallard Cloud
                       |
                Worker Registry
                       |
                 Job Scheduler
                       |
                Worker Protocol
                       |
          +------------+------------+
          |            |            |
        Linux        Mini PC      Android
        Worker       Worker       Worker
          |            |            |
        Docker       Native       Termux
        /K3s          Runtime      Python
```

### Worker Information

The worker registry stores:

| Field | Description |
|---|---|
| `worker_id` | Unique worker identifier |
| `platform` | Operating system or platform |
| `architecture` | CPU architecture |
| `runtime` | Execution environment |
| `agent_version` | Worker agent version |
| `capabilities` | Supported workloads and resources (JSONB) |
| `metadata` | Hardware and additional device information (JSONB) |
| `created_at` | Registration timestamp |
| `last_seen_at` | Most recent heartbeat |
| `updated_at` | Last registry update |

### Worker Database

A dedicated PostgreSQL `workers` table has been introduced.

Its initial structure supports:

- Worker registration.
- Persistent worker identity.
- Capability storage.
- Hardware metadata.
- Heartbeat tracking.

The `jobs` table also includes:

- `worker_id` — nullable foreign key referencing the assigned worker.
- `assigned_at` — timestamp indicating when the worker assignment occurred.

Worker registration and heartbeat API endpoints are planned.

### Worker Availability

Worker availability will be calculated from heartbeat timestamps rather than relying on a worker's own online/offline declaration.

For example:

```sql
last_seen_at > NOW() - INTERVAL '90 seconds'
```

The heartbeat timeout will be configurable.

### Worker Capabilities

Workers will declare their supported execution capabilities.

Example:

```json
{
  "worker_id": "mallard-android-01",
  "platform": "android",
  "architecture": "aarch64",
  "runtime": "termux",
  "capabilities": {
    "cpu": true,
    "gpu": false,
    "docker": false,
    "python": true,
    "numpy": true
  }
}
```

The scheduler will use these capabilities to determine workload compatibility.

## 6. Kubernetes Integration

Kubernetes remains the primary execution backend for containerized GPU workloads.

The current implementation:

- Creates Kubernetes Jobs through the Kubernetes Python client.
- Uses a dedicated trainer container image.
- Requests NVIDIA GPU resources.
- Applies memory resource limits.
- Uses the NVIDIA runtime class.
- Targets the configured GPU worker node.
- Mounts a host directory for training checkpoints.

The current GPU execution environment has been verified using:

- NVIDIA GeForce GTX 1650 SUPER
- NVIDIA GeForce GTX 1060
- NVIDIA GeForce GTX 750 Ti

Kubernetes is treated as an execution backend rather than a requirement for every Mallard Cloud worker.

Native workers will eventually execute compatible jobs without container orchestration.

## 7. Android Compute Worker

Mallard Cloud has successfully established its first non-Linux, rootless compute experiment using a Huawei Mate 20 Pro running Android 10 and Termux.

The device operates as an independently monitored edge node.

### Android Environment

| Property | Value |
|---|---|
| Node ID | `mallard-android-01` |
| Device | Huawei Mate 20 Pro |
| Architecture | ARM64 / aarch64 |
| Operating System | Android 10 |
| Execution Environment | Termux |
| Python | 3.14 |
| NumPy | 2.5.5 |
| GPU | Not currently supported |
| Docker | Not supported |
| Root Access | Not available |

### Monitoring Integration

The Android device runs a custom Prometheus exporter directly inside Termux.

The exporter provides:

- Device uptime.
- Memory information.
- Storage information.
- CPU frequency for available cores.
- Battery percentage.
- Battery temperature.
- Battery voltage.
- Battery current.
- Charging status.
- Exporter process memory.
- Collector availability.

Restricted Android kernel interfaces prevent access to some metrics, including device-wide CPU utilization, network traffic, and thermal-zone information.

These collectors are intentionally excluded rather than reporting misleading values.

### Infrastructure Integration

The Android exporter is integrated with the existing Prometheus deployment.

Grafana includes Android panels inside the existing Mallard cluster dashboard under the `EDGE WORKERS` section.

The Android node also has:

- Persistent exporter execution through tmux.
- Automatic startup using Termux:Boot.
- A dedicated DHCP reservation.
- Prometheus scraping.
- Battery alerting through the existing Alertmanager pipeline.

Android is represented as an edge compute resource, not a Kubernetes node.

### Local Machine Learning Experiment

A CPU-only MNIST training experiment has been successfully executed directly on Android using NumPy.

The experiment used:

| Parameter | Value |
|---|---:|
| Training samples | 10,000 |
| Test samples | 2,000 |
| Input neurons | 784 |
| Hidden neurons | 64 |
| Output neurons | 10 |
| Batch size | 128 |
| Epochs | 2 |
| Framework | NumPy |

Results:

| Metric | Epoch 1 | Epoch 2 |
|---|---:|---:|
| Training loss | 0.5763 | 0.4228 |
| Training accuracy | 83.12% | 88.53% |
| Test loss | 0.7057 | 0.5374 |
| Test accuracy | 79.15% | 85.15% |

The resulting model was successfully saved as a NumPy `.npz` artifact.

This demonstrates that Android can execute small machine learning workloads independently.

However, this experiment was performed locally and has not yet been integrated with the Mallard Cloud job scheduler.

## 8. Background Processing

Two primary background responsibilities currently operate within the platform.

**Job Dispatcher**

- Searches for queued jobs.
- Claims eligible jobs.
- Changes job status to `SUBMITTING`.
- Submits workloads to Kubernetes.
- Records submission failures.

**Job Reconciler**

- Checks active jobs in Kubernetes.
- Detects running workloads.
- Detects completed workloads.
- Detects failed workloads.
- Updates PostgreSQL accordingly.

The dispatcher and reconciler currently work together to maintain job lifecycle consistency.

Future worker-agent communication will introduce additional responsibilities:

**Worker Coordinator (planned)**

- Maintains worker registration.
- Processes worker heartbeats.
- Tracks worker availability.
- Matches workload requirements with worker capabilities.
- Assigns compatible jobs.
- Tracks worker execution progress.

## 9. API Specification

### Currently Implemented

| Method | Endpoint | Description |
|---|---|---|
| POST | `/jobs` | Submit a new job |
| GET | `/jobs` | List jobs |
| GET | `/jobs/{job_id}` | Retrieve a specific job |

Successful job submission returns HTTP `201 Created`.

### Planned Worker API

| Method | Endpoint | Description |
|---|---|---|
| POST | `/workers/register` | Register a compute worker |
| POST | `/workers/{worker_id}/heartbeat` | Update worker heartbeat |
| GET | `/workers` | List registered workers |
| GET | `/workers/{worker_id}` | Retrieve worker details |

### Planned Job Execution API

The worker protocol will eventually provide operations for:

- Requesting compatible jobs.
- Receiving job configurations.
- Reporting execution progress.
- Reporting job completion or failure.
- Uploading job artifacts.

The final endpoint design will be determined during worker-agent implementation.

## 10. Observability and Monitoring

Mallard Cloud uses the existing homelab observability infrastructure.

| Component | Responsibility |
|---|---|
| Prometheus | Metrics collection |
| Grafana | Monitoring dashboards |
| Alertmanager | Alert routing |
| PostgreSQL | Job and worker state |
| MLflow | Experiment tracking |

Current monitoring covers:

- GPU utilization.
- Host CPU and memory.
- Docker container health.
- Kubernetes node and pod health.
- Job execution.
- Android device health.
- Battery monitoring.
- Worker exporter availability.

The existing cluster dashboard combines infrastructure and edge-worker visibility while keeping Kubernetes node accounting separate from independent compute workers.

## 11. Current Implementation Status

| Capability | Status |
|---|---|
| FastAPI service | Implemented |
| PostgreSQL persistence | Implemented |
| Job state management | Implemented |
| Asynchronous job queue | Implemented |
| Background dispatcher | Implemented |
| Background reconciliation | Implemented |
| Kubernetes integration | Implemented |
| GPU workload execution | Verified |
| MLflow integration | Implemented |
| Job timestamps | Implemented |
| PostgreSQL concurrent job claiming | Implemented foundation |
| Global single-active-job restriction | Removed |
| `FOR UPDATE SKIP LOCKED` job claiming | Implemented |
| Worker registry database table | Implemented |
| Job-to-worker assignment columns | Implemented |
| Worker registration API | Planned |
| Worker heartbeat API | Planned |
| Worker capability matching | Planned |
| Resource-aware scheduling | Planned |
| Android Prometheus exporter | Implemented |
| Android Grafana integration | Implemented |
| Android automatic exporter startup | Implemented |
| Android local NumPy MNIST training | Verified |
| Android scheduler integration | Planned |
| Native worker agent | Planned |
| Distributed job execution across heterogeneous workers | Planned |

## 12. Development Roadmap

### Phase 1 — Job Lifecycle and Concurrency

- Remove global single-job execution restriction.
- Support concurrent job claiming.
- Validate concurrent dispatcher behavior.
- Improve Kubernetes submission recovery.
- Implement idempotent workload submission.
- Improve stale job detection.
- Implement retry management.
- Improve worker failure handling.
- Implement job cancellation.

### Phase 2 — Worker Registry and Communication

- Implement worker registration API.
- Implement worker heartbeat.
- Implement worker listing and inspection.
- Add worker authentication.
- Implement capability reporting.
- Add worker availability tracking.
- Build the common worker communication protocol.

### Phase 3 — Native Worker Agent

- Implement the Go-based Mallard worker agent.
- Implement worker registration.
- Implement heartbeat reporting.
- Implement job polling.
- Implement job execution.
- Implement progress reporting.
- Implement result uploading.
- Add worker-side resource monitoring.

### Phase 4 — Android Worker Integration

- Connect Termux to Mallard Cloud.
- Register `mallard-android-01`.
- Report Android capabilities.
- Receive compatible jobs.
- Execute NumPy training workloads.
- Report training metrics.
- Upload model artifacts.
- Validate worker recovery after disconnection.

### Phase 5 — Resource-Aware Scheduling

- Per-job resource requirements.
- Per-worker concurrency limits.
- CPU and memory admission control.
- GPU availability tracking.
- Workload-to-worker compatibility.
- Scheduling policies.
- Priority and queue management.
- Worker capacity management.

### Phase 6 — Logs and Artifacts

- Job log retrieval.
- Training output storage.
- Checkpoint management.
- Artifact APIs.
- Execution metrics.
- Model artifact versioning.
- MLflow integration for additional worker types.

### Phase 7 — Observability and Dashboard

- Unified worker dashboard.
- Worker availability monitoring.
- Worker resource utilization.
- Job execution history.
- Job-to-worker mapping.
- Centralized logs.
- GPU and CPU utilization.
- Platform health monitoring.

### Phase 8 — Platform Expansion

- Additional workload types.
- CPU-only workloads.
- Distributed training.
- Additional Linux compute nodes.
- Android and ARM64 workers.
- Additional architectures.
- General-purpose batch execution.
- Further hardware and runtime integrations.

## 13. Long-Term Vision

Mallard Cloud aims to evolve from a Kubernetes-based GPU job execution service into a heterogeneous self-hosted compute platform.

The platform will progressively abstract infrastructure differences through a unified control plane and worker protocol.

A worker may be:

- A Linux server running Docker.
- A Kubernetes-managed GPU node.
- A standalone mini PC.
- An ARM64 Android device running Termux.
- An embedded device with specialized execution capabilities.

Each worker declares its capabilities and executes only workloads compatible with its environment.

The platform is responsible for coordinating those resources, managing jobs, tracking execution, collecting results, and providing observability.

The long-term objective is to understand and implement the fundamental systems behind cloud infrastructure:

- Compute orchestration.
- Resource scheduling.
- Distributed systems.
- Infrastructure automation.
- Hardware utilization.
- Workload isolation.
- Worker coordination.
- Monitoring and observability.
- Fault tolerance.
- Distributed execution.

Rather than simply deploying existing cloud services, Mallard Cloud is intended to progressively implement its own control-plane functionality while leveraging proven infrastructure components where appropriate.

**Project philosophy:**

Build a private cloud one component at a time, understand every layer, and make the most of the hardware available.

*One platform. Multiple architectures. One compute environment.*
