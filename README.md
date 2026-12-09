![Github Banner](./docs/banner.png)

# Mallard Cloud

**A self-hosted heterogeneous compute platform.**

Mallard Cloud is an experimental compute orchestration platform designed to bring together different machines, architectures, and execution environments under one control plane.

It combines Kubernetes-based job execution with lightweight HTTP pull workers, allowing workloads to run across GPU servers, CPU machines, mini PCs, and edge devices such as Android phones.

The goal is to build a private, AWS-inspired compute platform while learning and implementing the infrastructure behind distributed computing: scheduling, worker coordination, resource management, fault tolerance, and observability.

> One platform. Different machines. Shared compute.

---

# The Lord of the Nodes Book I: The Fellowship of the Nodes

An account of the First Age of Mallard Cloud

It began with the forging of the Great Nodes.

Two were given to the GPU Lords, the fastest and fairest of all machines, blessed with the power to accelerate the great calculations.

One was given to the Mate20 Pro, a lord of great memory management, king of the Android halls, who ruled over the lands of Termux without root or container.

And one node was given to the Special One, the Mini PC, whose heart burned with a single desire:

**GPU**

For within each node was bound the strength and will to govern its own domain.

But they were all deceived.

For another node was made.

In the land of Ducks, in the fires of Mallard's Lab, the Great Mallard forged in secret a Master Node to control all others.

A node above all nodes.

A control plane above all execution.

A scheduler to bind their power.

A database to remember their deeds.

And a queue to command their destiny.

And into this Master Node was poured the power of PostgreSQL, the wisdom of FastAPI, and the ancient magic of Kubernetes.

**One API to command them all.**

**One database to find them.**

**One scheduler to bring them all, and in the shared compute bind them.**

**ONE NODE TO RULE THEM ALL.**

🦆 The Mallard Cloud Chronicles — Book I: The Fellowship of the Nodes

## Overview

Mallard Cloud separates workload orchestration from workload execution.

The control plane manages jobs, workers, assignments, execution state, and metrics. Compute nodes execute workloads using whichever execution environment is appropriate for their hardware.

There are currently two execution paths:

- **Kubernetes push execution** — The control plane dispatches jobs to Kubernetes, where containers execute on cluster nodes.
- **HTTP pull execution** — Independent workers connect to the API, claim compatible jobs, execute them locally, and report their results.

Both paths use a shared PostgreSQL-backed job queue.

Workers do not need Kubernetes, Docker, or even Linux to participate in the platform.

Mallard Cloud supports capability-aware scheduling and resource admission. Workers advertise supported workload types, execution accelerators, total and available system memory, GPU inventory and VRAM, platform, architecture, and per-worker concurrency limits.

The scheduler uses this information to determine whether a worker is eligible to claim a job.

The platform also exposes worker capacity information, making it possible to inspect current job slots, reported resources, and memory reservations.

## Architecture

```text
                    ┌─────────────────────────┐
                    │       Mallard Cloud     │
                    │                         │
                    │       FastAPI API       │
                    │                         │
                    │  Job Management         │
                    │  Worker Registry        │
                    │  Capability Matching    │
                    │  Authentication         │
                    │  Capacity Inspection    │
                    │  Metrics API            │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │       PostgreSQL        │
                    │                         │
                    │  Jobs                   │
                    │  Workers                │
                    │  Capabilities           │
                    │  Scheduling State       │
                    │  Metrics                │
                    └────────────┬────────────┘
                                 │
                 ┌───────────────┴────────────────┐
                 │                                │
        ┌────────▼────────┐              ┌────────▼────────┐
        │  Kubernetes     │              │  Pull Workers   │
        │  Dispatcher     │              │                 │
        │  & Reconciler   │              │  HTTP Polling    │
        └────────┬────────┘              │  Heartbeats      │
                 │                       │  Capability      │
        ┌────────▼────────┐              │  Matching        │
        │ Kubernetes Job  │              │  Round-Robin     │
        │                 │              │  Scheduling      │
        │ GPU / CPU       │              └────────┬────────┘
        │ Containers      │                       │
        └─────────────────┘              ┌────────▼────────┐
                                         │ Local Execution │
                                         │                 │
                                         │ CPU / GPU       │
                                         │ Edge Devices    │
                                         └─────────────────┘
```

### Technology stack

| Component | Technology |
|---|---|
| API | Python, FastAPI |
| Database | PostgreSQL |
| Database migrations | Goose |
| Container orchestration | Kubernetes / K3s |
| Worker communication | HTTP / REST |
| GPU workloads | NVIDIA, PyTorch |
| CPU workloads | Python, NumPy |
| Monitoring | Prometheus |
| Dashboards | Grafana |
| Notifications | Alertmanager, ntfy |
| Experiment tracking | MLflow |
| Object storage | Silo (S3-compatible) |
| Future native worker | Go |

## Execution Models

### 1. Kubernetes Push Execution

The Kubernetes controller claims eligible jobs from PostgreSQL and creates Kubernetes Jobs.

The reconciler monitors execution and updates the job state when workloads finish or fail.

This execution path is intended for containerized workloads, particularly GPU training.

### 2. HTTP Pull Workers

Pull workers independently connect to the Mallard Cloud API.

A worker:

1. Registers itself with the platform.
2. Advertises its hardware and execution capabilities.
3. Sends periodic heartbeats and resource reports.
4. Requests a compatible available job.
5. Executes the workload locally.
6. Reports metrics to the API.
7. Reports completion or failure.

Workers do not require inbound network connectivity. They only need to reach the API.

This makes the protocol suitable for heterogeneous and edge devices.

### Capability-Aware Scheduling

Workers advertise their capabilities during registration.

The scheduler uses this information to determine whether a worker can execute a particular job.

The current worker capability and resource model includes:

| Capability | Description |
|---|---|
| `job_types` | Workload types supported by the worker |
| `accelerators` | Supported execution accelerators, such as CPU or CUDA |
| `memory_mb` | Total system memory reported by the worker |
| `platform` | Operating system |
| `architecture` | CPU architecture |
| `available_memory_mb` | Currently available system memory, refreshed through worker resource reports |
| `max_concurrent_jobs` | Maximum number of jobs the worker may execute simultaneously |
| GPU inventory | GPU model and VRAM information |
| GPU available VRAM | Currently available VRAM reported by the worker |

Jobs can specify execution requirements, including:

- Required accelerator.
- Supported platforms.
- Supported architectures.
- Minimum system memory (`min_memory_mb`).
- GPU VRAM requirements (`min_vram_mb`).

A worker can only claim a job when its advertised capabilities and current resource availability satisfy the job requirements.

For example, a CPU-only worker cannot claim a CUDA-required job, even if it has an NVIDIA GPU physically installed.

Hardware inventory and executable capabilities are deliberately separate. A GPU is not considered available for workload execution until the worker advertises a compatible execution backend.

The scheduler supports:

- Capability matching by workload type.
- CPU and CUDA accelerator matching.
- Platform and architecture restrictions.
- Configurable per-worker concurrency.
- RAM-aware admission.
- GPU VRAM-aware admission.
- Per-worker round-robin workload scheduling.

#### Round-Robin Workload Scheduling

Workers supporting multiple workload types use a per-worker scheduling cursor to rotate between supported workload types.

The scheduling behavior is:

1. A worker's first claim preserves global FIFO ordering.
2. After a successful claim, the worker records the claimed workload type.
3. Subsequent claims prioritize the next supported workload type in the worker's capability list.
4. Workload types without eligible queued jobs are skipped.
5. Scheduling wraps around to the beginning of the supported workload list.
6. FIFO ordering is preserved within each workload type.

The scheduling cursor advances only after a successful claim.

This helps prevent workers supporting multiple workloads from repeatedly favoring one workload type while other supported workloads remain queued.

#### Resource-Aware Admission

RAM admission checks total system memory and recently reported available memory.

The scheduler also accounts for memory reservations from jobs assigned since the latest resource report. This prevents concurrent claims from repeatedly consuming the same reported free-memory capacity.

GPU VRAM admission similarly accounts for existing job reservations.

These checks are admission estimates based on reported resources and declared job requirements, not hard runtime memory limits.

Concurrent claims from the same worker are serialized through database locking. This protects per-worker concurrency limits, scheduling state, and resource reservations when multiple claim requests arrive simultaneously.

#### Worker Capacity Inspection

Mallard Cloud provides a capacity endpoint for inspecting a worker's current scheduling capacity.

The endpoint reports:

- Worker identity and execution environment.
- Online/offline status.
- Last heartbeat and resource-report timestamps.
- Running job count.
- Maximum concurrent jobs.
- Available job slots.
- Total and reported available system memory.
- Reserved and schedulable system memory.
- Reported available VRAM.
- Reserved and schedulable VRAM.
- Supported workload types and accelerators.

For example:

```http
GET /workers/laptop-test/capacity
```

The capacity information distinguishes between resources reported by the worker and resources reserved by jobs assigned since its latest resource report.

This provides visibility into the scheduler's admission calculations without requiring access to the worker itself.

## Job Lifecycle

Mallard Cloud uses a shared job lifecycle:

```text
QUEUED
   │
   ├── Kubernetes Dispatcher
   │
   └── Compatible Pull Worker
          │
          ▼
        RUNNING
          │
        ┌──┴───────────┐
        │              │
        ▼              ▼
    SUCCEEDED        FAILED
                      │
                      ▼
                   Retry Check
                    /       \
                   /         \
              QUEUED        FAILED
```

Available states:

- `QUEUED`
- `SUBMITTING`
- `RUNNING`
- `SUCCEEDED`
- `FAILED`
- `CANCELLED`

Kubernetes jobs use `SUBMITTING` while the controller creates their execution resources. Pull workers transition directly from `QUEUED` to `RUNNING`.

### Reliability

The platform includes several mechanisms to handle failures:

- Atomic job claiming using PostgreSQL `FOR UPDATE SKIP LOCKED`.
- Concurrent job execution with configurable per-worker limits.
- Execution-target filtering.
- Capability-aware worker scheduling.
- Per-worker round-robin workload scheduling.
- FIFO ordering within workload types.
- RAM-aware worker admission and memory reservations.
- GPU VRAM-aware admission and reservations.
- Per-worker claim serialization to protect concurrency and resource limits.
- Prevention of duplicate job claims under concurrent requests.
- Idempotent Kubernetes job submission and recovery.
- Worker heartbeat monitoring.
- Automatic recovery of jobs assigned to disconnected workers.
- Exponential retry backoff.
- Maximum attempt limits.
- Worker ownership validation.
- Job cancellation.
- Subprocess termination when a worker receives a cancellation request.

The retry delay follows:

```text
delay = min(30 * 2^(attempt - 1), 600)
```

Both infrastructure failures and worker-reported workload failures follow the retry policy. Cancellation is terminal and does not trigger a retry.

Jobs that have no currently compatible worker remain queued until an eligible worker becomes available or the job is otherwise handled.

## Worker Protocol

Workers communicate with the API through authenticated HTTP endpoints.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/workers/register` | Register a worker and advertise capabilities |
| POST | `/workers/{worker_id}/heartbeat` | Send heartbeat |
| POST | `/workers/{worker_id}/claim` | Claim a compatible available job |
| GET | `/workers/{worker_id}/jobs/{job_id}/status` | Check job status |
| POST | `/workers/{worker_id}/jobs/{job_id}/metrics` | Submit metrics |
| POST | `/workers/{worker_id}/jobs/{job_id}/complete` | Report success |
| POST | `/workers/{worker_id}/jobs/{job_id}/fail` | Report failure |
| GET | `/workers` | List registered workers |
| GET | `/workers/{worker_id}` | Inspect a worker |
| GET | `/workers/{worker_id}/jobs` | List a worker's jobs |
| GET | `/workers/{worker_id}/capacity` | Inspect worker capacity and resource reservations |

Worker authentication currently uses a shared bearer token configured through `WORKER_TOKEN`.

Registration stores worker information, including:

- Worker ID.
- Platform and architecture.
- Runtime and agent version.
- Supported job types.
- Execution accelerators.
- Total system memory and currently available system memory.
- Per-worker maximum concurrent jobs.
- Hardware inventory.
- Additional metadata.

The worker registry tracks online and offline status using worker heartbeats.

Individual worker credentials and credential revocation are planned.

## Workloads

Mallard Cloud is being developed with machine learning workloads as its first major use case.

### Currently implemented

| Workload | Description | Status |
|---|---|---|
| `fake` | Synthetic workload for testing the worker protocol and metrics | Implemented |
| `gpu_demo` | PyTorch GPU demonstration workload | Implemented |
| `mnist_mlp` | NumPy-based MNIST multilayer perceptron training through pull workers | Implemented; Validated end-to-end |

The `fake` workload is available through the pull-worker execution path. The GPU demonstration currently uses Kubernetes execution.

### MNIST MLP Training

A real MNIST MLP training workload is now implemented in the Python pull worker.

The initial implementation uses NumPy for CPU-based training and supports:

- MNIST dataset loading.
- Configurable MLP hidden-layer size.
- Configurable epochs, batch size, and learning rate.
- Forward propagation and backpropagation.
- Training and test loss.
- Training and test accuracy.
- Epoch-level metric reporting through the existing metrics API.

The first production training run completed successfully on `mallard-i7-mpc` using CPU-only execution.

**Production validation — Job 2**

| Setting | Value |
|---|---|
| Execution path | HTTP pull worker |
| Worker | `mallard-i7-mpc` |
| Backend | Python / NumPy |
| Accelerator | CPU |
| Epochs | 2 |
| Batch size | 64 |
| Hidden size | 128 |
| Learning rate | 0.001 |
| Final status | `SUCCEEDED` |
| Attempts | 1 |

Training results:

| Metric | Epoch 1 | Epoch 2 |
|---|---:|---:|
| Training loss | 1.5815 | 1.1098 |
| Training accuracy | 66.39% | 78.12% |
| Test loss | 1.5643 | 1.0860 |
| Test accuracy | 67.69% | 78.90% |

All eight epoch-level metrics were successfully persisted in PostgreSQL.

This validates the end-to-end CPU pull-worker training workflow, including job submission, scheduling, dataset loading, model execution, metric reporting, and persistence.

These results are an initial functional validation, not a hardware performance benchmark.

### Cross-Hardware MLP Training — Next Milestone

The longer-term goal is to support the same training workload across different hardware and execution environments.

![Fleet Worker](./docs/fleet.png)

The intended execution paths are:

| Worker type | Intended training backend |
|---|---|
| NVIDIA GPU worker | PyTorch CUDA |
| Linux CPU worker | NumPy |
| Android / Termux worker | NumPy |

The next stages include:

- PyTorch CUDA execution for compatible GPU workers.
- Android pull-worker execution of the integrated MNIST trainer.
- Model artifact uploads.
- Checkpoint support.
- Scheduling across compatible heterogeneous workers.
- Comparing training performance across different hardware.

The NumPy CPU pull-worker implementation is already working. GPU and Android integration remain separate milestones.

## Current Infrastructure

Mallard Cloud is developed and tested on a self-hosted homelab environment.

The current compute environment includes:

| Node | Hardware | Intended role |
|---|---|---|
| `mallardhub` | Intel i7 + GTX 1060 3GB | Control plane, infrastructure, GPU training |
| `mallard-server2` | Intel i3 Gen 10 + GTX 1650 Super 4GB | Kubernetes GPU training |
| `mallard-server3` | Intel i7 + GTX 750 Ti 2GB | Experimental pull worker |
| `mallard-i7-mpc` | Intel i7-1060NG7 | CPU pull worker |
| `mallard-android-01` | Huawei Mate 20 Pro | Android edge worker |

The Android device runs Python through Termux without root access or container support.

A standalone NumPy MNIST experiment has already been verified on the device. Integration with the production Mallard Cloud training workload remains a future milestone.

GPU resources must not be allocated to Kubernetes and independent pull-worker execution simultaneously. GPU scheduling across execution paths requires explicit resource ownership.

## Observability

Monitoring is an important part of the platform.

The current infrastructure uses:

- **Prometheus** for metrics collection.
- **Grafana** for dashboards.
- **Alertmanager** for alert routing.
- **MLflow** for experiment tracking.
- **ntfy** for notifications.

Monitoring includes:

- Host CPU and memory usage.
- GPU utilization.
- Kubernetes node and pod health.
- Job execution metrics.
- Worker availability.
- Android device health and battery information.

Centralized workload logs, live job views, and artifact management are planned.

## Project Structure

The main application is organized around the API, job management, worker communication, and Kubernetes execution.

```text
scribs/
├── app/
│   ├── main.py
│   ├── database.py
│
│   ├── jobs/
│   │   ├── router.py
│   │   ├── repository.py
│   │   ├── schemas.py
│   │   └── service.py
│
│   ├── workers/
│   │   ├── router.py
│   │   ├── repository.py
│   │   ├── schemas.py
│   │   └── reaper.py
│
│   ├── kubernetes/
│   │   ├── dispatcher.py
│   │   ├── reconciler.py
│   │   ├── controller.py
│   │   └── ...
│
│   └── migrations/
│
├── worker/
│   ├── main.py
│   ├── __init__.py
│   ├── runner.py
│   └── trainers/
│       ├── mnist_mlp.py
│       └── mnist_data.py
│
├── tests/
├── migrate.sh
└── README.md
```

## Running Locally

Mallard Cloud is currently an early-development project. The following instructions describe the local API and pull-worker development setup.

### Requirements

- Python 3.14+
- `uv`
- PostgreSQL
- Kubernetes access for Kubernetes execution
- NVIDIA drivers and compatible GPU runtime for GPU workloads

### Environment Variables

Configure the application environment:

```env
DATABASE_URL=postgresql://user:password@localhost:5432/mallard
WORKER_TOKEN=your-worker-token
ENABLE_K8S_CONTROLLER=0
```

`ENABLE_K8S_CONTROLLER=0` disables the Kubernetes controller, allowing the API and pull workers to be tested independently.

### Database Migrations

Run the migrations:

```bash
./migrate.sh
```

### Start the API

```bash
WORKER_TOKEN=your-worker-token \
uv run uvicorn app.main:app --port 8000
```

### Start a Pull Worker

In another terminal:

```bash
API_URL=http://localhost:8000 \
WORKER_TOKEN=your-worker-token \
WORKER_ID=laptop-test \
uv run python -m worker.main
```

### Inspect Registered Workers

```bash
curl http://localhost:8000/workers \
  -H "Authorization: Bearer your-worker-token"
```

### Inspect Worker Capacity

```bash
curl http://localhost:8000/workers/laptop-test/capacity \
  -H "Authorization: Bearer your-worker-token"
```

### Submit a Test Job

Submit a synthetic workload:

```bash
curl -X POST http://localhost:8000/jobs \
  -H 'Content-Type: application/json' \
  -d '{
    "config": {
      "type": "fake",
      "steps": 100,
      "delay_s": 0.1
    }
  }'
```

To submit an MNIST MLP training job:

```bash
curl -X POST http://localhost:8000/jobs \
  -H 'Content-Type: application/json' \
  -d '{
    "config": {
      "type": "mnist_mlp",
      "epochs": 2,
      "batch_size": 64,
      "learning_rate": 0.001,
      "hidden_size": 128
    }
  }'
```

The pull worker must advertise support for the requested workload and satisfy the job's execution requirements.

## Development Roadmap

Mallard Cloud is actively evolving. The roadmap separates implemented infrastructure from planned platform capabilities.

| Phase | Area | Status |
|---|---|---|
| 1 | Job lifecycle, concurrency, retries and cancellation | Complete |
| 2 | Worker registry and communication | Complete |
| 3 | Python pull worker and worker protocol | Complete |
| 4 | Capability-aware scheduling, per-worker concurrency, RAM and VRAM admission, round-robin scheduling | Implemented |
| 5 | Android pull-worker integration | In progress |
| 6 | Logs, artifacts and live job views | Planned |
| 7 | Worker observability and capacity inspection | Implemented / ongoing |
| 8 | NumPy MNIST MLP CPU training through pull workers | Implemented; production-tested |
| 9 | PyTorch CUDA pull-worker training | Planned |
| 10 | Cross-hardware scheduling and training validation | In progress |

### Upcoming Milestones

- Integrate the MNIST trainer with Android pull workers.
- Add PyTorch CUDA execution for compatible GPU workers.
- Expand capability-aware scheduling for heterogeneous training workloads.
- Implement model artifact and checkpoint uploads.
- Compare training performance across CPU and GPU hardware.
- Improve worker resource and hardware capability detection.
- Add CPU-load-aware resource admission.
- Introduce more advanced scheduling policies and queue fairness.
- Add per-worker authentication credentials.
- Improve centralized logs and live execution views.
- Develop a native Go worker agent.
- Support additional architectures and execution environments.
- Add additional Android devices as experimental edge workers.

## Design Principles

Mallard Cloud is guided by a few core principles:

**1. The control plane is independent of execution.**  
Kubernetes is one execution backend, not the platform itself.

**2. Workers should be heterogeneous.**  
Different operating systems, architectures, and execution environments should be able to participate.

**3. Hardware should be useful, not discarded.**  
The platform should make it possible to combine GPUs, CPUs, mini PCs, and edge devices.

**4. Reliability matters.**  
Worker failures, network interruptions, and interrupted jobs should be handled by the platform.

**5. Build the infrastructure, not just the interface.**  
Scheduling, coordination, metrics, and resource management are important parts of the learning and engineering goals.

## Project Status

Mallard Cloud is a working prototype under active development.

The platform currently includes:

- PostgreSQL-backed job management and lifecycle transitions.
- Kubernetes push execution and reconciliation.
- HTTP pull-worker registration and execution.
- Worker heartbeats and availability tracking.
- Capability-aware worker scheduling.
- Per-worker round-robin workload scheduling with FIFO ordering within workload types.
- Configurable per-worker concurrency limits.
- RAM-aware worker admission using available-memory reports and job memory reservations.
- GPU VRAM-aware admission and reservations.
- Worker capacity inspection through the API.
- Concurrent claim coordination and duplicate-claim prevention.
- Job retries and recovery.
- Worker ownership validation and cancellation.
- Idempotent metric ingestion and metrics APIs.
- NumPy-based MNIST MLP training through the pull-worker execution path.
- Production validation of CPU-based MNIST training, including epoch-level training and test metrics.
- Prometheus and Grafana-based infrastructure monitoring.

The scheduler can match jobs against worker workload types, accelerators, platform, architecture, and memory requirements. Pull workers support configurable concurrency limits, while resource-aware admission considers reported available memory and VRAM, including reservations for jobs claimed since the latest resource report.

Concurrent scheduling tests verify that jobs are not claimed more than once, heterogeneous workers only claim compatible workloads, and concurrent requests respect per-worker concurrency and resource reservation limits.

The next major milestone is expanding real MNIST MLP training across heterogeneous hardware, starting with Android CPU workers and PyTorch CUDA workers. Model artifact storage and checkpoint support will extend the platform beyond metric reporting.

This is a long-term engineering project focused on understanding and building the foundations of a private heterogeneous compute platform.

---

**Mallard Cloud**  
*One platform. Different machines. Shared compute.*

## License

Copyright 2026 Mallard

Licensed under the Apache License, Version 2.0.
See [LICENSE](LICENSE) for details.
