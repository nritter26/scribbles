# Mallard Cloud
### Platform Overview & Technical Specification

**Project:** Mallard Cloud  
**Category:** Self-hosted Compute & GPU Job Orchestration Platform  
**Status:** Early Development / Working Prototype  
**Architecture:** Hybrid Kubernetes (push) + Pull-based Heterogeneous Workers  
**Last updated:** 2026-12-07

---

## 1. Overview

Mallard Cloud is a self-hosted compute platform designed to manage and execute workloads across heterogeneous personal server infrastructure.

Its initial focus is GPU-based machine learning workloads, using Kubernetes to schedule and execute jobs on available hardware.

The platform is expanding beyond Kubernetes-managed workloads toward a unified compute environment that manages Linux servers, mini PCs, and Android devices as independent compute workers.

The platform aims to provide an educational and extensible alternative to understanding cloud infrastructure by implementing its own job management, scheduling, resource management, worker coordination, and observability capabilities.

The long-term vision is an AWS-inspired private compute platform that makes efficient use of available homelab hardware, regardless of operating system, architecture, or execution environment.

**Core architectural principle:**

Mallard Cloud owns the control plane and worker coordination layer. Individual workers are not required to share the same operating system, container runtime, or execution technology.

## 2. Core Architecture

| Component | Technology | Responsibility |
|---|---|---|
| API Server | Python, FastAPI | Accepts job requests, serves job and metric data, hosts the worker protocol |
| Database | PostgreSQL | Stores jobs, workers, metrics, assignments, and lifecycle timestamps |
| Job Dispatcher | Python | Claims queued jobs and submits them to Kubernetes (push path) |
| Job Reconciler | Python | Reconciles Kubernetes execution state with PostgreSQL |
| Kubernetes Orchestrator | Kubernetes / K3s | Manages containerized workloads |
| Worker Registry | PostgreSQL, FastAPI | Worker identities, capabilities, and heartbeats |
| Pull Worker Client | Python (`worker/`) | Registers, polls for jobs, runs trainers, streams metrics, reports results |
| Worker Reaper | Python | Requeues (or fails, once retries are exhausted) running jobs whose worker stopped sending heartbeats |
| GPU Workers | NVIDIA GPU, PyTorch | Execute GPU-based machine learning workloads |
| Native Worker Agent | Go (planned) | Possible replacement for the Python client on constrained devices |
| Observability | Prometheus, Grafana | Infrastructure, worker, and workload metrics |

### Execution Architecture

Two execution paths share one job queue in PostgreSQL:

```text
                     Client
                       |
                       v
                 FastAPI Server  <------------------+
                       |                            |
                       v                            | HTTPS/HTTP (pull)
                  PostgreSQL                        |
                 +---------+          register, heartbeat, claim,
                 | Jobs    |          metrics, complete / fail
                 | Workers |                        |
                 | Metrics |                        |
                 +---------+                        |
                    |    |                          |
        push path   |    |   pull path              |
                    v    +------------------> Pull workers
            Job Dispatcher                   (GPU boxes, mini PCs,
                    |                         Android / Termux)
                    v
               Kubernetes
                    |
                GPU Jobs
                    |
                    v
          Job Reconciler -> PostgreSQL
```

- **Push path (Kubernetes):** the dispatcher claims a queued job, creates a Kubernetes Job, and the reconciler tracks it.
- **Pull path (workers):** a worker registers, heartbeats, and claims jobs itself over HTTP. No inbound connectivity to the worker is required, which is what makes Android and other constrained devices viable.

Kubernetes remains an important execution backend, but it no longer defines the boundaries of the platform.

## 3. Job Management

The platform uses an asynchronous job-submission model. Clients submit jobs through the REST API, and jobs are persisted in PostgreSQL with a `QUEUED` status.

### Job Lifecycle

```text
Push path (Kubernetes):

QUEUED -> SUBMITTING -> RUNNING -> SUCCEEDED
                           |
                           +-----> FAILED

Pull path (worker):

QUEUED -> RUNNING -> SUCCEEDED
             |
             +-----> FAILED   (reported by the worker, or retries exhausted after an infrastructure failure)

Infrastructure failure (worker lost, worker restarted):

SUBMITTING / RUNNING -> QUEUED   (attempt < max_attempts, after a backoff delay)
SUBMITTING / RUNNING -> FAILED   (attempts exhausted)

QUEUED / SUBMITTING / RUNNING -> CANCELLED
```

A pull worker claims a job directly into `RUNNING`, because claiming and starting are the same moment for a worker. The `worker_id`, `assigned_at`, and `started_at` columns are set in that single update.

### Retries and Backoff

Failures caused by infrastructure, rather than by the workload itself, are retried. A single SQL update either returns the job to `QUEUED` while `attempt < max_attempts`, or marks it `FAILED` with the error recorded.

On requeue the job's `worker_id`, `assigned_at`, `started_at`, and `finished_at` are cleared, and `retry_after` is set to `now + min(30 s * 2^(attempt - 1), 600 s)`. Claimers skip jobs whose `retry_after` is still in the future. The job's metrics are deleted so the next attempt starts with a clean series. `attempt` is incremented every time a job is claimed.

A failure reported by a worker through the `fail` endpoint is terminal: the trainer ran and failed, so the job goes straight to `FAILED` without a retry.

### Supported Job Types

The submission service currently accepts:

- `gpu_demo` — GPU training demonstration using PyTorch (Kubernetes path).
- `fake` — synthetic trainer that emits a decreasing loss curve. Used to validate the worker protocol end to end.

`mnist_mlp` is defined in the API schemas but is not yet accepted by the submission service, and the pull worker does not have a trainer for it yet.

### Job Information

Each job record contains:

- Job ID, job status, job configuration (JSONB), error information, MLflow run ID
- Assigned worker ID (nullable) and assignment timestamp (nullable)
- Retry state: `attempt`, `max_attempts`, and `retry_after` (backoff deadline, nullable)
- Creation, start, completion, and last-update timestamps (`TIMESTAMPTZ`)

### Job Configuration

Workload configuration is validated through Pydantic models using a discriminated union on the `type` field, so each workload can define its own configuration without a separate submission API.

Example (`fake`):

```json
{
  "config": {
    "type": "fake",
    "steps": 100,
    "delay_s": 0.1
  }
}
```

## 4. Concurrency and Queue Management

The previous global single-active-job restriction (an advisory lock plus a partial unique index) has been removed.

Job claiming uses PostgreSQL row-level locking:

```sql
SELECT job_id
FROM jobs
WHERE job_status = 'QUEUED'
  AND (retry_after IS NULL OR retry_after <= NOW())
ORDER BY created_at, job_id
LIMIT 1
FOR UPDATE SKIP LOCKED;
```

Several claimers (the dispatcher and any number of pull workers) can therefore take different queued jobs without blocking each other.

```text
                 PostgreSQL
                      |
                   Job Queue
                      |
          +-----------+-----------+
          |           |           |
        Job 101     Job 102     Job 103
          |           |           |
     Dispatcher    Worker A    Worker B
```

**Important distinction:** concurrent job claiming is implemented and exercised. Routing jobs to the *right kind* of worker is not (see Known Limitations).

## 5. Worker Management

A worker is an independently registered compute resource. Workers do not need to run Kubernetes or Docker.

### Worker Protocol (implemented)

All worker endpoints require a bearer token (`Authorization: Bearer <WORKER_TOKEN>`).

```text
register -> loop { claim -> run trainer -> stream metrics -> complete | fail }
                \-> heartbeat every 15 s (separate thread)
```

- **Register:** idempotent upsert on `worker_id`; refreshes capabilities and `last_seen_at`. Any job still `RUNNING` under that worker ID is treated as orphaned (the worker restarted) and is requeued, or failed if its attempts are exhausted.
- **Heartbeat:** every 15 seconds. An unknown worker gets a 404 and must register again.
- **Claim:** returns `200` with the job, or `204` when the queue is empty. Also counts as a heartbeat. Each claim increments the job's `attempt`.
- **Metrics:** batched (up to 50 points or 1 second). The API rejects batches for jobs the worker does not own or that are no longer running.
- **Complete / fail:** only the worker that owns the job can finish it.

### Worker Information

| Field | Description |
|---|---|
| `worker_id` | Unique worker identifier |
| `platform` | Operating system or platform |
| `architecture` | CPU architecture |
| `runtime` | Execution environment |
| `agent_version` | Worker agent version |
| `capabilities` | Supported workloads and resources (JSONB) |
| `metadata` | Hardware and additional device information (JSONB) |
| `created_at` / `last_seen_at` / `updated_at` | Registry timestamps |

### Worker Availability and Loss Detection

Availability is derived from heartbeat timestamps, not from a worker's own declaration.

The reaper runs every 15 seconds and handles any `RUNNING` job whose worker has not been seen for 60 seconds, with the error `worker lost: <worker_id>`. The job is requeued with backoff, or marked `FAILED` once its attempts are exhausted (see Retries and Backoff). Worker-loss detection was verified by killing a worker mid-job.

A worker that comes back and re-registers under the same ID triggers the same requeue-or-fail path for its orphaned jobs, with the error `worker restarted: <worker_id>`.

### Worker Classes (design)

Workers are grouped by what they can run. The same categories are used in Portainer today and are intended to become platform-level scheduling attributes:

| Class | Definition | Example hardware |
|---|---|---|
| `gpu-worker-hi` | NVIDIA GPU with more than 3 GB VRAM | GTX 1650 SUPER, GTX 1060 |
| `gpu-worker-lo` | NVIDIA GPU with less than 3 GB VRAM | GTX 750 Ti |
| `cpu-worker` | No NVIDIA GPU | Mini PCs |
| `android-worker` | Termux on Android, pulls jobs over the API | Huawei Mate 20 Pro |

Jobs will declare the class and minimum tier they need; a `lo` job may run on a `hi` worker but not the reverse. VRAM will be stored as a number and the tier derived from it.

### Capabilities Example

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

## 6. Metrics

Training metrics are stored in PostgreSQL and exposed through the API.

```text
metrics(metric_id, job_id, key, step, ts, value)
UNIQUE (job_id, key, step)
```

- The unique key makes retries safe: workers can re-send a batch after a network failure and the insert uses `ON CONFLICT DO NOTHING`. Verified by restarting the API mid-job.
- `ts` is the insert time of the batch, so points in the same batch share a timestamp. Use `step` as the x-axis.
- When a job is requeued, its metrics are deleted so a retry starts with a clean series.
- Volumes are small (an MNIST MLP is on the order of 10^4 rows per job), so plain PostgreSQL is sufficient and TimescaleDB is not needed.

`GET /jobs/{job_id}/metrics` supports:

| Parameter | Description |
|---|---|
| `key` | Filter by metric name, e.g. `loss_train` |
| `after_id` | Return only points with `metric_id` greater than this (incremental polling, future WebSocket live view) |
| `limit` | 1 to 5000, default 1000 |

## 7. Kubernetes Integration

Kubernetes remains the execution backend for containerized GPU workloads.

The current implementation:

- Creates Kubernetes Jobs through the Kubernetes Python client.
- Uses a dedicated trainer container image.
- Requests NVIDIA GPU resources and applies memory limits.
- Uses the NVIDIA runtime class.
- Targets the configured GPU worker node.
- Mounts a host directory for training checkpoints.

GPU execution has been verified on:

- NVIDIA GeForce GTX 1650 SUPER
- NVIDIA GeForce GTX 1060
- NVIDIA GeForce GTX 750 Ti

The Kubernetes controller can be switched off with `ENABLE_K8S_CONTROLLER=0`, which is how pull workers are tested without the dispatcher competing for jobs. The reconciler only considers jobs without a `worker_id`.

## 8. Android Compute Worker

Mallard Cloud has established its first non-Linux, rootless compute experiment using a Huawei Mate 20 Pro running Android 10 and Termux.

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

A custom Prometheus exporter runs inside Termux and provides uptime, memory, storage, CPU frequency, battery percentage/temperature/voltage/current, charging status, exporter memory, and collector availability.

Restricted Android kernel interfaces prevent device-wide CPU utilization, network traffic, and thermal-zone metrics. Those collectors are intentionally excluded rather than reporting misleading values.

The exporter is integrated with Prometheus, Grafana (`EDGE WORKERS` section of the cluster dashboard), and Alertmanager (battery alerts), runs persistently under tmux, and starts automatically with Termux:Boot. The device has a DHCP reservation.

Android is an edge compute resource, not a Kubernetes node. It is intended to join the platform through the pull protocol.

### Local Machine Learning Experiment

A CPU-only MNIST training experiment ran directly on Android with NumPy (10,000 training samples, 2,000 test samples, 784-64-10 network, batch size 128, 2 epochs).

| Metric | Epoch 1 | Epoch 2 |
|---|---:|---:|
| Training loss | 0.5763 | 0.4228 |
| Training accuracy | 83.12% | 88.53% |
| Test loss | 0.7057 | 0.5374 |
| Test accuracy | 79.15% | 85.15% |

The model was saved as a NumPy `.npz` artifact. This ran locally and is not yet integrated with the job scheduler.

## 9. Background Processing

**Job Dispatcher (push path)**

- Claims queued jobs and sets them to `SUBMITTING`.
- Submits workloads to Kubernetes and records submission failures.

**Job Reconciler (push path)**

- Checks active Kubernetes-backed jobs and updates PostgreSQL for running, completed, or failed workloads.

**Worker Reaper (pull path)**

- Runs every 15 seconds.
- Requeues with backoff, or fails once attempts are exhausted, `RUNNING` jobs whose worker's `last_seen_at` is older than 60 seconds.

## 10. API Specification

### Jobs

| Method | Endpoint | Description |
|---|---|---|
| POST | `/jobs` | Submit a new job (`201 Created`) |
| GET | `/jobs` | List jobs (`job_status`, `limit`, `offset`) |
| GET | `/jobs/{job_id}` | Retrieve a job |
| GET | `/jobs/{job_id}/metrics` | Retrieve a job's metrics (`key`, `after_id`, `limit`) |

### Worker protocol (bearer token required)

| Method | Endpoint | Description |
|---|---|---|
| POST | `/workers/register` | Register or refresh a worker |
| POST | `/workers/{worker_id}/heartbeat` | Update `last_seen_at` |
| POST | `/workers/{worker_id}/claim` | Claim the next queued job (`200` job / `204` none) |
| POST | `/workers/{worker_id}/jobs/{job_id}/metrics` | Submit a batch of metric points |
| POST | `/workers/{worker_id}/jobs/{job_id}/complete` | Mark the job succeeded |
| POST | `/workers/{worker_id}/jobs/{job_id}/fail` | Mark the job failed with an error |

### Planned

| Method | Endpoint | Description |
|---|---|---|
| GET | `/workers` | List registered workers |
| GET | `/workers/{worker_id}` | Worker details |
| GET | `/jobs/{job_id}/logs` | Job log retrieval |
| WS | `/jobs/{job_id}/stream` | Live metric stream |

Artifact upload endpoints will be designed during the artifacts phase.

## 11. Running Locally

### Configuration

| Variable | Used by | Description |
|---|---|---|
| `DATABASE_URL` | API | PostgreSQL connection string |
| `WORKER_TOKEN` | API, worker | Shared bearer token for the worker protocol |
| `ENABLE_K8S_CONTROLLER` | API | `1` (default) runs the dispatcher/reconciler, `0` disables them |
| `API_URL` | worker | Base URL of the API |
| `WORKER_ID` | worker | Worker identity (defaults to the hostname) |

### Steps

```bash
# 1. Apply migrations
./migrate.sh

# 2. Start the API (without the Kubernetes controller, for pull-worker testing)
ENABLE_K8S_CONTROLLER=0 uv run uvicorn app.main:app --port 8000

# 3. Start a worker (from the project root, as a module)
API_URL=http://localhost:8000 \
WORKER_TOKEN=<token> \
WORKER_ID=laptop-test \
uv run python -m worker.main

# 4. Submit a job
curl -s -X POST http://localhost:8000/jobs \
  -H 'Content-Type: application/json' \
  -d '{"config": {"type": "fake", "steps": 100, "delay_s": 0.1}}'

# 5. Read the metrics
curl -s "http://localhost:8000/jobs/<id>/metrics?key=loss_train&limit=5"
```

For workers on other machines, start uvicorn with `--host 0.0.0.0` and point `API_URL` at an address the worker can reach.

### Project Layout

```text
app/
  main.py           FastAPI app, lifespan (reaper, optional K8s controller)
  database.py       connection pool
  jobs/             job API, repository, schemas, service
  workers/          worker protocol: router, repository, schemas, reaper
  kubernetes/       dispatcher, reconciler, controller, Kubernetes Job builder
  migrations/       goose SQL migrations
worker/             pull client: main loop, trainer runner, trainers/
```

## 12. Observability and Monitoring

| Component | Responsibility |
|---|---|
| Prometheus | Metrics collection |
| Grafana | Monitoring dashboards |
| Alertmanager | Alert routing |
| PostgreSQL | Job, worker, and training-metric state |
| MLflow | Experiment tracking |

Current monitoring covers GPU utilization, host CPU and memory, Docker container health, Kubernetes node and pod health, job execution, Android device health, battery monitoring, and worker exporter availability.

## 13. Current Implementation Status

| Capability | Status |
|---|---|
| FastAPI service | Implemented |
| PostgreSQL persistence | Implemented |
| Job state management | Implemented |
| Asynchronous job queue | Implemented |
| Kubernetes dispatcher and reconciler | Implemented |
| GPU workload execution on Kubernetes | Verified |
| MLflow integration | Implemented |
| Global single-active-job restriction | Removed |
| `FOR UPDATE SKIP LOCKED` job claiming | Implemented |
| Worker registry and job-to-worker columns | Implemented |
| Worker registration, heartbeat, claim, complete, fail API | Implemented |
| Worker bearer-token authentication | Implemented (single shared token) |
| Python pull worker client | Implemented, verified on a laptop with the `fake` trainer |
| Worker loss detection (reaper) | Implemented, verified |
| Retry with exponential backoff for infrastructure failures | Implemented |
| Requeue of orphaned jobs when a worker re-registers | Implemented |
| Metrics ingestion from workers (idempotent) | Implemented, verified |
| `GET /jobs/{id}/metrics` with incremental cursor | Implemented, verified |
| Worker listing and inspection API | Planned |
| Worker capability matching and worker classes (CPU / GPU Hi / GPU Lo / Android) | Planned |
| Resource-aware scheduling | Planned |
| Worker container image and GPU worker on server 2 | Planned (next) |
| Real trainer (`mnist_mlp`) on pull workers | Planned |
| Live metric WebSocket | Planned |
| Android Prometheus exporter and Grafana integration | Implemented |
| Android local NumPy MNIST training | Verified |
| Android pull-worker integration | Planned |
| Go worker agent | Planned |

## 14. Known Limitations

- **One shared queue, no routing.** The Kubernetes dispatcher and pull workers claim from the same `QUEUED` pool. Run one path at a time (`ENABLE_K8S_CONTROLLER=0` for pull workers) until jobs can state which kind of worker they need.
- **Trainer mismatch.** The Kubernetes path runs `gpu_demo`; pull workers only have the `fake` trainer.
- **Capabilities are hardcoded in the client.** The worker currently registers a fixed GPU description instead of detecting its hardware.
- **Single shared token.** There is no per-worker credential or revocation yet.
- **No retry on completion.** If `complete` or `fail` cannot reach the API, the job stays `RUNNING` until the worker is lost or re-registers, at which point it is requeued (or failed if attempts are exhausted), so finished work may be re-run. A worker whose job was already reaped receives a conflict response when it reports.
- **Retries only cover infrastructure failures.** A failure reported by a worker is terminal and is not retried.
- **Ownership checks are not atomic.** The `complete`, `fail`, and `metrics` endpoints check ownership in a read before the update, and the updates filter on job ID and status only. If a job is reaped and claimed by another worker between the two steps, the original worker could still finish it. Planned fix: put `worker_id` in the UPDATE's `WHERE` clause.
- **Metric flushing is synchronous.** It happens on the thread reading trainer output; a hung API can stall training output. A background sender is the planned fix.
- **Non-finite values.** A `NaN` loss cannot be carried in JSON and its batch would be rejected.
- **No logs or artifacts yet.** Only metrics and final status are reported.

## 15. Development Roadmap

### Phase 1 — Job Lifecycle and Concurrency
- [x] Remove global single-job execution restriction.
- [x] Support concurrent job claiming.
- [ ] Validate concurrent dispatcher behavior under load.
- [ ] Improve Kubernetes submission recovery.
- [x] Implement idempotent workload submission.
- [x] Detect stale pull jobs (worker reaper).
- [x] Retry infrastructure failures with exponential backoff (`attempt`, `max_attempts`, `retry_after`).
- [ ] Retry policy for worker-reported failures.
- [ ] Implement job cancellation for pull workers.

### Phase 2 — Worker Registry and Communication
- [x] Worker registration API.
- [x] Worker heartbeat.
- [x] Worker authentication (shared token).
- [x] Capability reporting (stored, not yet used for scheduling).
- [x] Worker availability tracking via heartbeat.
- [ ] Worker listing and inspection endpoints.
- [ ] Per-worker credentials.

### Phase 3 — Pull Worker Client and Native Agent
- [x] Python pull client: register, heartbeat, claim, execute, report.
- [x] Progress reporting via metrics.
- [ ] Package the client as a GPU-enabled container image.
- [ ] Hardware detection for capabilities.
- [ ] Result and artifact uploading.
- [ ] Go agent for constrained devices (optional).

### Phase 4 — Worker Classes and Scheduling
- [ ] Worker classes: `cpu-worker`, `gpu-worker-hi`, `gpu-worker-lo`, `android-worker`.
- [ ] Per-job requirements (class, minimum tier, VRAM).
- [ ] Route Kubernetes-bound jobs and pull jobs to the right path.
- [ ] Per-worker concurrency limits.
- [ ] CPU and memory admission control.
- [ ] Priority and queue management.

### Phase 5 — Android Worker Integration
- [ ] Run the pull client in Termux.
- [ ] Register `mallard-android-01` with Android capabilities.
- [ ] Execute NumPy training workloads.
- [ ] Report training metrics.
- [ ] Upload model artifacts.
- [ ] Validate recovery after disconnection.

### Phase 6 — Logs, Artifacts, and Live View
- [ ] Job log retrieval.
- [ ] WebSocket live metric stream.
- [ ] Checkpoint management and artifact APIs.
- [ ] Model artifact versioning.
- [ ] MLflow integration for pull workers.

### Phase 7 — Observability and Dashboard
- [ ] Unified worker dashboard.
- [ ] Worker availability and resource utilization.
- [ ] Job execution history and job-to-worker mapping.
- [ ] Centralized logs.
- [ ] Platform health monitoring.

### Phase 8 — Platform Expansion
- [ ] Additional workload types (`mnist_mlp` and beyond).
- [ ] CPU-only workloads.
- [ ] Distributed training.
- [ ] Additional Linux compute nodes and architectures.
- [ ] General-purpose batch execution.

## 16. Long-Term Vision

Mallard Cloud aims to evolve from a Kubernetes-based GPU job execution service into a heterogeneous self-hosted compute platform.

The platform progressively abstracts infrastructure differences through a unified control plane and worker protocol.

A worker may be:

- A Linux server running Docker.
- A Kubernetes-managed GPU node.
- A standalone mini PC.
- An ARM64 Android device running Termux.
- An embedded device with specialized execution capabilities.

Each worker declares its capabilities and executes only workloads compatible with its environment. The platform coordinates those resources, manages jobs, tracks execution, collects results, and provides observability.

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
