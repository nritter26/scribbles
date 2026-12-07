# Mallard Cloud

**A self-hosted heterogeneous compute platform.**

Mallard Cloud is an experimental compute orchestration platform designed to bring together different machines, architectures, and execution environments under one control plane.

It combines Kubernetes-based job execution with lightweight HTTP pull workers, allowing workloads to run across GPU servers, CPU machines, mini PCs, and edge devices such as Android phones.

The goal is to build a private, AWS-inspired compute platform while learning and implementing the infrastructure behind distributed computing: scheduling, worker coordination, resource management, fault tolerance, and observability.

> One platform. Different machines. Shared compute.

---

## Overview

Mallard Cloud separates workload orchestration from workload execution.

The control plane manages jobs, workers, assignments, execution state, and metrics. Compute nodes execute workloads using whichever execution environment is appropriate for their hardware.

There are currently two execution paths:

- **Kubernetes push execution** — The control plane dispatches jobs to Kubernetes, where containers execute on cluster nodes.
- **HTTP pull execution** — Independent workers connect to the API, claim available jobs, execute them locally, and report their results.

Both paths use a shared PostgreSQL-backed job queue.

This means a worker does not need Kubernetes, Docker, or even Linux to participate in the platform.

## Architecture

```text
                    ┌─────────────────────────┐
                    │       Mallard Cloud     │
                    │                         │
                    │       FastAPI API       │
                    │                         │
                    │  Job Management         │
                    │  Worker Registry        │
                    │  Authentication         │
                    │  Metrics API            │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │       PostgreSQL        │
                    │                         │
                    │  Jobs                   │
                    │  Workers                │
                    │  Metrics                │
                    │  Assignments            │
                    └────────────┬────────────┘
                                 │
                 ┌───────────────┴────────────────┐
                 │                                │
        ┌────────▼────────┐              ┌────────▼────────┐
        │  Kubernetes     │              │  Pull Workers   │
        │  Dispatcher     │              │                 │
        │  & Reconciler   │              │  HTTP Polling    │
        └────────┬────────┘              └────────┬────────┘
                 │                                │
        ┌────────▼────────┐              ┌────────▼────────┐
        │ Kubernetes Job  │              │ Local Execution │
        │                 │              │                 │
        │ GPU / CPU       │              │ CPU / GPU       │
        │ Containers      │              │ Edge Devices    │
        └─────────────────┘              └─────────────────┘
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
| Notifications | Alertmanager |
| Experiment tracking | MLflow |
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
2. Sends periodic heartbeats.
3. Requests an available job.
4. Executes the workload locally.
5. Streams metrics to the API.
6. Reports completion or failure.

Workers do not require inbound network connectivity. They only need to reach the API.

This makes the protocol suitable for heterogeneous and edge devices.

## Job Lifecycle

Mallard Cloud uses a shared job lifecycle:

```text
QUEUED
   │
   ├── Kubernetes Dispatcher
   │
   └── Pull Worker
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
- Concurrent job execution.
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

## Worker Protocol

Workers communicate with the API through authenticated HTTP endpoints.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/workers/register` | Register a worker |
| POST | `/workers/{worker_id}/heartbeat` | Send heartbeat |
| POST | `/workers/{worker_id}/claim` | Claim an available job |
| GET | `/workers/{worker_id}/jobs/{job_id}/status` | Check job status |
| POST | `/workers/{worker_id}/jobs/{job_id}/metrics` | Submit metrics |
| POST | `/workers/{worker_id}/jobs/{job_id}/complete` | Report success |
| POST | `/workers/{worker_id}/jobs/{job_id}/fail` | Report failure |

Worker authentication currently uses a shared bearer token configured through `WORKER_TOKEN`.

Workers can report hardware capabilities and metadata during registration. Capability-aware scheduling and individual worker credentials are planned.

## Workloads

Mallard Cloud is being developed with machine learning workloads as its first major use case.

### Currently implemented

| Workload | Description | Status |
|---|---|---|
| `fake` | Synthetic workload for testing the worker protocol and metrics | Implemented |
| `gpu_demo` | PyTorch GPU demonstration workload | Implemented |
| `mnist_mlp` | MNIST multilayer perceptron training | In development |

### MLP Training — A Core Goal

A major near-term milestone is implementing a real MNIST MLP workload that can execute across different hardware.

The intended execution paths are:

| Worker type | Training backend |
|---|---|
| NVIDIA GPU worker | PyTorch |
| Linux CPU worker | NumPy |
| Android / Termux worker | NumPy |

The planned workload will support:

- MNIST dataset training.
- Configurable MLP architecture and training parameters.
- Training and validation metrics.
- Model artifact uploads.
- Checkpoint support.
- Execution across compatible heterogeneous workers.

The objective is to submit one training job through Mallard Cloud and let the platform route it to a suitable worker.

**Cross-hardware MLP scheduling is not yet implemented.**

## Current Infrastructure

Mallard Cloud is developed and tested on a self-hosted homelab environment.

The current compute environment includes:

| Node | Hardware | Intended role |
|---|---|---|
| `mallardhub` | Intel i7 + GTX 1060 3GB | Control plane, infrastructure, GPU training |
| `mallard-server2` | Intel i3 Gen 10 + GTX 1650 4GB | GPU training |
| `mallard-server3` | Intel i7 + GTX 750 Ti 3GB | GPU training |
| Additional mini PCs | CPU-based systems | CPU workers |
| `mallard-android-01` | Huawei Mate 20 Pro | Android edge worker |

The Android device runs Python through Termux without root access or container support.

A standalone NumPy MNIST experiment has already been verified on the device. Integration with the Mallard Cloud job scheduler is a future milestone.

## Observability

Monitoring is an important part of the platform.

The current infrastructure uses:

- **Prometheus** for metrics collection.
- **Grafana** for dashboards.
- **Alertmanager** for alert routing.
- **MLflow** for experiment tracking.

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
│   │
│   ├── jobs/
│   │   ├── router.py
│   │   ├── repository.py
│   │   ├── schemas.py
│   │   └── service.py
│   │
│   ├── workers/
│   │   ├── router.py
│   │   ├── repository.py
│   │   ├── schemas.py
│   │   └── reaper.py
│   │
│   ├── kubernetes/
│   │   ├── dispatcher.py
│   │   ├── reconciler.py
│   │   ├── controller.py
│   │   └── ...
│   │
│   └── migrations/
│
├── worker/
│   ├── main.py
│   ├── client.py
│   ├── runner.py
│   └── trainers/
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

The worker should claim the job, execute it, stream metrics, and report its final status.

## Development Roadmap

Mallard Cloud is actively evolving. The roadmap separates completed infrastructure from planned platform capabilities.

| Phase | Area | Status |
|---|---|---|
| 1 | Job lifecycle, concurrency, retries and cancellation | Complete |
| 2 | Worker registry and communication | Partially complete |
| 3 | Pull worker client and native agent | Partially complete |
| 4 | Worker classes and capability-aware scheduling | Planned |
| 5 | Android worker integration | In progress |
| 6 | Logs, artifacts and live job views | Planned |
| 7 | Unified worker observability | In progress |
| 8 | MLP training and platform expansion | In progress |

### Upcoming milestones

- Worker listing and inspection APIs.
- Per-worker authentication credentials.
- Hardware capability detection.
- CPU, memory, GPU and VRAM-aware scheduling.
- Worker classes and job requirements.
- Per-worker concurrency and resource admission control.
- Android pull-worker integration.
- NumPy CPU and PyTorch GPU MLP training.
- Model artifacts and checkpoint uploads.
- Centralized logs and live execution views.
- Native Go worker agent.
- Support for additional architectures and execution environments.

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

The job lifecycle, Kubernetes execution path, pull-worker protocol, worker heartbeats, retry handling, cancellation, and metric ingestion are implemented.

The next major step is turning the worker registry into a capability-aware scheduling system and integrating real MLP training across GPU and CPU workers.

This is a long-term engineering project focused on understanding and building the foundations of a private heterogeneous compute platform.

---

**Mallard Cloud**  
*One platform. Different machines. Shared compute.*
