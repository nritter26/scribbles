![GitHub Banner](./docs/banner.png)

# Scribbles Cloud

**A self-hosted heterogeneous compute platform.**

Scribbles Cloud is an experimental compute orchestration platform designed to bring together different machines, architectures, and execution environments under one control plane.

It combines Kubernetes-based job execution with lightweight HTTP pull workers, allowing workloads to run across GPU servers, CPU machines, mini PCs, and edge devices such as Android phones.

The goal is to build a private, AWS-inspired compute platform while learning and implementing the infrastructure behind distributed computing: scheduling, worker coordination, resource management, fault tolerance, observability, and experiment management.

> One platform. Different machines. Shared compute.

---

# The Lord of the Nodes
## Book I: The Fellowship of the Nodes

*An account of the First Age of Scribbles Cloud.*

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

🦆 The Scribbles Cloud Chronicles — Book I: The Fellowship of the Nodes

---

# Overview

Scribbles Cloud separates workload orchestration from workload execution.

The control plane manages jobs, workers, assignments, execution state, and metrics. Compute nodes execute workloads using whichever execution environment is appropriate for their hardware.

The platform currently provides two execution models:

- **Kubernetes push execution** — The control plane dispatches jobs to Kubernetes, where containers execute on cluster nodes.
- **HTTP pull execution** — Independent workers connect to the API, claim compatible jobs, execute them locally, and report their results.

Both execution models share a PostgreSQL-backed job management system.

Workers do not need Kubernetes, Docker, or even Linux to participate in the platform.

Scribbles Cloud supports capability-aware scheduling and resource admission. Workers advertise supported workload types, execution accelerators, total and available system memory, GPU inventory and VRAM, platform, architecture, and concurrency limits.

The scheduler uses this information to determine whether a worker is eligible to execute a job.

## The Scribbles Ecosystem

Scribbles has evolved beyond its original job orchestration service into a collection of independent components.

| Component | Responsibility | Status |
|---|---|---|
| Scribbles Cloud | Job orchestration and compute control plane | Operational |
| Scribbles Workers | Distributed workload execution | Operational |
| Scribbles Board | Experiment management and platform interface | Deployed |
| MLflow | Experiment tracking and run management | Deployed; run, parameter, metric, dataset, and lifecycle synchronization validated |
| Silo | S3-compatible object storage | Deployed; artifact lifecycle ongoing |
| Prometheus | Metrics collection | Deployed |
| Grafana | Infrastructure dashboards | Deployed |
| Loki | Centralized log aggregation | Deployed; integration ongoing |
| Scribbles Intelligence | Training analysis and reporting | Architecture established |
| ntfy | Operational notifications | Deployed |
| Telegram | Intelligence report delivery | Planned integration |

Each component has a distinct responsibility.

Scribbles Cloud owns job execution, scheduling, and the authoritative job lifecycle.

Scribbles Board provides the experiment management interface and is built on top of the Scribbles Cloud API.

MLflow tracks experiment runs, metrics, and execution metadata. The Scribbles API owns run creation and synchronization, while the Board uses MLflow as a read-only source for experiment information.

Silo provides S3-compatible object storage for the future artifact and checkpoint lifecycle.

Scribbles Intelligence operates independently as a read-only analysis service.

---

# Architecture

```text
                       Scribbles Ecosystem
                               |
              ┌────────────────┴────────────────┐
              |                                 |
       Scribbles Cloud                    Scribbles Board
        Control Plane                   Experiment Interface
              |                                 |
       ┌──────┴──────┐                  ┌───────┴────────┐
       |             |                  |                |
    FastAPI      PostgreSQL          Cloud API         MLflow
       |             |              Integration     Read-only
       |             |                                Access
       ├─────────────┤
       |             |
  Kubernetes     Pull Workers
  Dispatcher     HTTP Polling
       |             |
       v             v
  Kubernetes     Local Execution
     Jobs        CPU / GPU / Edge
       |             |
       └──────┬──────┘
              |
              v
         Compute Fleet

              |
       Metrics and Status
              |
              v
       PostgreSQL
              |
       Background Sync
              |
              v
            MLflow
       Experiments / Runs
              |
              v
          Scribbles Board


             Artifact Layer
                    |
       ┌────────────┴────────────┐
       |                         |
    Silo                  MLflow Artifacts
  Object Storage          Tracking Integration


             Observability Layer
                      |
         ┌────────────┼────────────┐
         |            |            |
     Prometheus     Grafana       Loki
         |
     Infrastructure
       Metrics


             Intelligence Layer
                      |
            Scribbles Intelligence
                 (Go Service)
                      |
             ┌────────┼────────┐
             |        |        |
          Scribbles  MLflow  Prometheus
             API
                      |
              Statistics Engine
                      |
               Structured Report
                      |
                 Local LLM
                  llama-swap
                      |
                  Telegram
```

## Technology Stack

| Component | Technology |
|---|---|
| API | Python, FastAPI |
| Database | PostgreSQL |
| Database migrations | Goose |
| Container orchestration | Kubernetes / K3s |
| Worker communication | HTTP / REST |
| GPU workloads | NVIDIA, PyTorch |
| CPU workloads | Python, NumPy |
| Board interface | Go / HTMX |
| Intelligence service | Go |
| Local LLM inference | llama-swap |
| Monitoring | Prometheus |
| Dashboards | Grafana |
| Logging | Loki |
| Notifications | Alertmanager, ntfy |
| Intelligence delivery | Telegram |
| Experiment tracking | MLflow |
| Object storage | Silo (S3-compatible) |
| Backup | Litestream |
| Future native worker | Go |

---

# Execution Models

## 1. Kubernetes Push Execution

The Kubernetes controller claims eligible jobs from PostgreSQL and creates Kubernetes Jobs.

The reconciler monitors execution and updates job states when workloads finish or fail.

This execution path is intended for containerized workloads, particularly GPU training.

## 2. HTTP Pull Workers

Pull workers independently connect to the Scribbles Cloud API.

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

## Capability-Aware Scheduling

Workers advertise their capabilities during registration.

The scheduler uses this information to determine whether a worker can execute a particular job.

| Capability | Description |
|---|---|
| `job_types` | Supported workload types |
| `accelerators` | Supported execution accelerators, such as CPU or CUDA |
| `memory_mb` | Total system memory |
| `platform` | Operating system |
| `architecture` | CPU architecture |
| `available_memory_mb` | Currently available system memory |
| `max_concurrent_jobs` | Maximum concurrent workload count |
| GPU inventory | GPU model and VRAM information |
| GPU available VRAM | Currently available GPU memory |

Jobs can specify execution requirements, including:

- Required accelerator.
- Supported platforms.
- Supported architectures.
- Minimum system memory (`min_memory_mb`).
- GPU VRAM requirements (`min_vram_mb`).

A worker can only claim a job when its advertised capabilities and current resource availability satisfy the job requirements.

Hardware inventory and executable capabilities are deliberately separate. A physically installed GPU is not considered available for workload execution until the worker advertises a compatible execution backend.

### Scheduling Features

- Capability matching by workload type.
- CPU and CUDA accelerator matching.
- Platform and architecture restrictions.
- Configurable per-worker concurrency.
- RAM-aware admission.
- GPU VRAM-aware admission.
- Per-worker round-robin workload scheduling.
- FIFO ordering within workload types.
- Resource reservation tracking.

### Round-Robin Workload Scheduling

Workers supporting multiple workload types use a per-worker scheduling cursor to rotate between supported workload types.

The scheduling behavior is:

1. A worker's first claim preserves global FIFO ordering.
2. After a successful claim, the worker records the claimed workload type.
3. Subsequent claims prioritize the next supported workload type.
4. Workload types without eligible queued jobs are skipped.
5. Scheduling wraps around to the beginning of the supported workload list.
6. FIFO ordering is preserved within each workload type.

The scheduling cursor advances only after a successful claim.

### Resource-Aware Admission

RAM admission checks total system memory and recently reported available memory.

The scheduler also accounts for memory reservations from jobs assigned since the latest resource report.

GPU VRAM admission similarly accounts for existing job reservations.

These checks are admission estimates based on reported resources and declared job requirements, not hard runtime memory limits.

Concurrent claims from the same worker are serialized through database locking to protect concurrency limits, scheduling state, and resource reservations.

### Worker Capacity Inspection

Scribbles Cloud provides an endpoint for inspecting a worker's current scheduling capacity.

```http
GET /workers/laptop-test/capacity
```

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

This provides visibility into scheduler admission calculations without requiring direct access to the worker.

---

# Job Lifecycle

Scribbles Cloud uses a shared job lifecycle.

```text
                  QUEUED
                     |
          ┌──────────┴──────────┐
          |                     |
   Kubernetes Dispatcher   Pull Worker
          |                     |
          v                     v
      SUBMITTING             RUNNING
          |                     |
          v                     |
       RUNNING                  |
          |                     |
          └──────────┬──────────┘
                     |
              ┌──────┴──────┐
              |             |
              v             v
          SUCCEEDED       FAILED
                            |
                        Retry Check
                         /       \
                        v         v
                     QUEUED     FAILED
```

Available states:

- `QUEUED`
- `SUBMITTING`
- `RUNNING`
- `SUCCEEDED`
- `FAILED`
- `CANCELLED`

Kubernetes jobs use `SUBMITTING` while the controller creates their execution resources.

Pull workers transition directly from `QUEUED` to `RUNNING`.

## Reliability

The platform includes:

- Atomic job claiming using PostgreSQL `FOR UPDATE SKIP LOCKED`.
- Concurrent job execution with configurable per-worker limits.
- Execution-target filtering.
- Capability-aware worker scheduling.
- Per-worker round-robin scheduling.
- FIFO ordering within workload types.
- RAM-aware worker admission and reservations.
- GPU VRAM-aware admission and reservations.
- Per-worker claim serialization.
- Duplicate job claim prevention.
- Idempotent Kubernetes job submission and recovery.
- Worker heartbeat monitoring.
- Automatic recovery of jobs assigned to disconnected workers.
- Exponential retry backoff.
- Maximum attempt limits.
- Worker ownership validation.
- Job cancellation.
- Subprocess termination when a worker receives a cancellation request.

Retry delay:

```text
delay = min(30 * 2^(attempt - 1), 600)
```

Both infrastructure failures and worker-reported workload failures follow the retry policy.

Cancellation is terminal and does not trigger a retry.

Jobs without a currently compatible worker remain queued until an eligible worker becomes available or the job is otherwise handled.

---

# Worker Protocol

Workers communicate with the API through authenticated HTTP endpoints.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/workers/register` | Register worker and capabilities |
| POST | `/workers/{worker_id}/heartbeat` | Send heartbeat |
| POST | `/workers/{worker_id}/claim` | Claim compatible job |
| GET | `/workers/{worker_id}/jobs/{job_id}/status` | Check job status |
| POST | `/workers/{worker_id}/jobs/{job_id}/metrics` | Submit metrics |
| POST | `/workers/{worker_id}/jobs/{job_id}/complete` | Report success |
| POST | `/workers/{worker_id}/jobs/{job_id}/fail` | Report failure |
| GET | `/workers` | List workers |
| GET | `/workers/{worker_id}` | Inspect worker |
| GET | `/workers/{worker_id}/jobs` | List worker jobs |
| GET | `/workers/{worker_id}/capacity` | Inspect worker capacity |

Worker authentication currently uses a shared bearer token configured through `WORKER_TOKEN`.

Individual worker credentials and credential revocation are planned.

---

# Workloads

Scribbles Cloud is being developed with machine learning workloads as its first major use case.

## Currently Implemented

| Workload | Description | Status |
|---|---|---|
| `fake` | Synthetic workload for protocol and metrics testing | Implemented |
| `gpu_demo` | PyTorch GPU demonstration workload | Implemented |
| `mnist_mlp` | MNIST multilayer perceptron training | Implemented and validated |

## MNIST MLP Training

The MNIST MLP workload is implemented in the Python pull worker with two execution backends:

- **NumPy:** CPU workers, including lightweight environments such as Android / Termux.
- **PyTorch:** Compatible NVIDIA CUDA workers.

The worker selects its backend using the job's `requirements.accelerator` value.

CUDA jobs require an available PyTorch CUDA runtime. They do not silently fall back to CPU execution.

PyTorch is installed separately in GPU-worker environments rather than included in the common worker dependencies. This keeps the default worker lightweight for CPU-only and Android deployments.

The workload supports:

- MNIST dataset loading.
- Configurable MLP hidden-layer size.
- Configurable epochs, batch size, and learning rate.
- Forward propagation and backpropagation.
- Training and test loss.
- Training and test accuracy.
- Epoch-level metric reporting through the existing metrics API.

## Cross-Hardware Validation

The same MNIST MLP workload has completed end-to-end validation across four execution environments.

| Environment | Hardware | Backend | Status |
|---|---|---|---|
| Linux CPU | `mallard-i7-mpc` | NumPy | Validated |
| NVIDIA GPU | GTX 1060 3GB | PyTorch CUDA | Validated |
| NVIDIA GPU | GTX 1650 SUPER 4GB | PyTorch CUDA | Validated |
| Android | Huawei Mate 20 Pro | NumPy / Termux | Validated |

All four environments successfully reported epoch-level training and test metrics through the shared API, with metrics persisted in PostgreSQL.

### CPU Validation — Job 2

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

All eight epoch-level metrics were persisted in PostgreSQL.

### CUDA Validation — GTX 1060 3GB

| Setting | Value |
|---|---|
| Execution path | HTTP pull worker |
| Worker | `mallardhub-gpu` |
| Backend | Python / PyTorch |
| Accelerator | CUDA |
| Minimum requested VRAM | 512 MB |
| Epochs | 2 |
| Batch size | 64 |
| Hidden size | 128 |
| Learning rate | 0.001 |
| Final status | `SUCCEEDED` |
| Attempts | 1 |

Training results:

| Metric | Epoch 1 | Epoch 2 |
|---|---:|---:|
| Training loss | 1.6635 | 1.1967 |
| Training accuracy | 63.39% | 75.38% |
| Test loss | 1.6466 | 1.1706 |
| Test accuracy | 65.16% | 76.88% |

This validates CUDA capability advertisement, accelerator-aware scheduling, VRAM requirement matching, GPU execution, and metric persistence.

### CUDA Validation — GTX 1650 SUPER 4GB

| Setting | Value |
|---|---|
| Execution path | HTTP pull worker |
| Worker | `mallard-server2` |
| Hardware | NVIDIA GTX 1650 SUPER 4GB |
| Backend | Python / PyTorch |
| Accelerator | CUDA |
| Epochs | 2 |
| Final status | `SUCCEEDED` |

Training results:

| Metric | Epoch 1 | Epoch 2 |
|---|---:|---:|
| Training loss | 1.4981 | 1.0587 |
| Training accuracy | 69.69% | 78.59% |
| Test loss | 1.4794 | 1.0312 |
| Test accuracy | 71.58% | 80.63% |

All eight epoch-level metrics were successfully persisted in PostgreSQL.

Both NVIDIA GPU workers have now completed the same MNIST workload through independent pull-worker environments.

### Android Validation — Job 5

| Setting | Value |
|---|---|
| Execution path | HTTP pull worker |
| Worker | `mallard-android-01` |
| Device | Huawei Mate 20 Pro (LYA-L29) |
| Operating system | Android 10 |
| Architecture | ARM64 (`aarch64`) |
| Runtime | Python 3.14.10 / NumPy 2.5.5 |
| Backend | NumPy |
| Accelerator | CPU |
| Epochs | 2 |
| Batch size | 64 |
| Hidden size | 128 |
| Learning rate | 0.001 |
| Minimum requested memory | 512 MB |
| Execution duration | Approximately 62.17 seconds |
| Final status | `SUCCEEDED` |
| Attempts | 1 |

Training results:

| Metric | Epoch 1 | Epoch 2 |
|---|---:|---:|
| Training loss | 1.5462 | 1.1294 |
| Training accuracy | 66.37% | 76.15% |
| Test loss | 1.5237 | 1.1027 |
| Test accuracy | 67.71% | 77.00% |

All eight epoch-level metrics were successfully reported through the worker metrics API and persisted in PostgreSQL.

This validates that an unrooted Android device can participate as a CPU edge worker without Kubernetes or Docker.

These results are functional validations, not controlled hardware performance benchmarks.

### Cross-Hardware Training Fleet

![Fleet Worker](./docs/fleet.png)

The current validation matrix:

| Worker | Hardware | Training backend |
|---|---|---|
| `mallardhub-gpu` | GTX 1060 3GB | PyTorch CUDA |
| `mallard-server2` | GTX 1650 SUPER 4GB | PyTorch CUDA |
| `mallard-i7-mpc` | Intel i7 | NumPy |
| `mallard-android-01` | Huawei Mate 20 Pro | NumPy |

The next stages include comparative performance evaluation, artifact uploads, checkpoint support, and broader scheduling validation.

---

# MLflow Experiment Tracking

**Status: Deployed; end-to-end run, parameter, metric, dataset, and lifecycle synchronization validated.**

Scribbles integrates with MLflow to provide experiment tracking for distributed workloads.

The integration connects the job lifecycle managed by Scribbles Cloud with the experiment tracking capabilities of MLflow.

PostgreSQL remains the authoritative source of job, configuration, metric, and dataset-provenance data. MLflow acts as the downstream experiment tracking and visualization system.

## Integration Architecture

```text
             Pull Worker
                  |
                  v
             Scribbles API
                  |
           ┌──────┴────────┐
           |               |
           v               v
       PostgreSQL        MLflow
       Source of         Experiment
         Truth            Tracking
           |               ^
           |               |
           └── Background ─┘
                 Sync
                  |
                  v
             Scribbles Board
              Read-only View
```

The API owns MLflow run creation, parameter, metric, and dataset synchronization, and lifecycle synchronization.

Workers never communicate directly with MLflow. They report execution data to the Scribbles API, which persists it in PostgreSQL before the background synchronization process forwards it to MLflow.

The background synchronization loop runs independently of job scheduling and worker execution. MLflow connectivity or synchronization failures do not block workers from claiming or executing jobs.

The Board uses MLflow as a read-only data source for experiment information. It does not own or modify the experiment lifecycle.

## Run Creation and Metadata

When a pull worker claims a job, the API creates an associated MLflow run and stores its run ID against the job.

Each run is associated with the Scribbles job that produced it.

The integration attaches execution metadata as MLflow tags, including:

- Scribbles job ID.
- Job type.
- Worker ID.
- Execution target.
- Attempt number.
- Operating system platform.
- CPU architecture.
- Worker runtime.
- Execution accelerator.

This makes it possible to identify where an experiment ran and which execution environment produced its results.

One MLflow run represents one logical Scribbles job. Retry attempts reuse the associated run rather than creating a separate experiment run for every attempt.

## Parameter Synchronization

Job configuration parameters are synchronized from PostgreSQL to the associated MLflow run.

The synchronization process:

1. Reads jobs with pending MLflow parameter synchronization.
2. Converts supported scalar configuration values into MLflow parameters.
3. Sends the parameters to the associated MLflow run.
4. Marks the job's parameters as synchronized only after successful delivery.
5. Retries failed synchronization during subsequent iterations.

The workload type discriminator is not logged as a training parameter because it is already represented by the Scribbles job metadata tags.

For the MNIST MLP workload, configuration values such as epochs, batch size, learning rate, hidden-layer size, and seed can be inspected alongside the run's metrics.

## Metric Synchronization

Training workers submit metrics through the existing Scribbles worker metrics API.

The API first persists metrics in PostgreSQL. A separate background synchronization loop then forwards pending metrics to MLflow.

The synchronization process:

1. Reads unsynchronized metrics from PostgreSQL.
2. Groups metrics by MLflow run ID.
3. Sends metric batches to MLflow.
4. Marks metrics as synchronized after successful delivery.
5. Retries failed synchronization during subsequent iterations.

Metrics are logged with their corresponding training steps, allowing experiment progression to be inspected through MLflow.

The current MNIST MLP workload reports:

| Metric | Description |
|---|---|
| `loss` | Training loss |
| `accuracy` | Training accuracy |
| `loss_test` | Test loss |
| `accuracy_test` | Test accuracy |

The synchronization process uses best-effort delivery. Because MLflow metric logging does not provide an idempotency key, a crash after MLflow accepts a batch but before PostgreSQL records the acknowledgement can result in duplicate metric history.

## Dataset Provenance

Scribbles records the datasets used by a workload and associates them with the corresponding MLflow run.

Workers report dataset metadata through the Scribbles API. The API validates and persists each dataset record in PostgreSQL before the background synchronization loop forwards it to MLflow.

The current MNIST workload reports separate dataset inputs for:

- **Training:** the MNIST training images and labels.
- **Evaluation:** the MNIST test images and labels.

Each dataset record includes:

| Field | Description |
|---|---|
| `name` | Dataset name |
| `digest` | SHA256 fingerprint of the canonical dataset manifest |
| `source_type` | Dataset source type |
| `source` | Source location metadata |
| `schema` | Feature and target shape and dtype metadata |
| `profile` | Dataset profile, including example and feature counts |
| `context` | `training` or `evaluation` |
| `files` | Source filenames and their individual SHA256 hashes |

The worker calculates SHA256 hashes for the source files and builds a deterministic dataset fingerprint from the manifest.

PostgreSQL retains the full 64-character SHA256 digest. MLflow's dataset digest field has a shorter maximum length, so the integration sends a 36-character digest prefix to that field and preserves the complete SHA256 value in the custom `scribbles.dataset.sha256` input tag.

This keeps the full dataset fingerprint available for provenance checks while remaining compatible with MLflow's digest length constraint.

Dataset records are uniquely associated with a job, dataset name, digest, and context. Successful synchronization is acknowledged in PostgreSQL. Failed synchronization leaves the records pending for a later retry.

The current integration tracks dataset identity and provenance metadata. It does not yet upload the dataset files themselves to Silo or MLflow artifact storage.

## Job Lifecycle Synchronization

Scribbles job states are mapped to corresponding MLflow run statuses.

| Scribbles job status | MLflow run status |
|---|---|
| `RUNNING` | `RUNNING` |
| `SUCCEEDED` | `FINISHED` |
| `FAILED` | `FAILED` |
| `CANCELLED` | `KILLED` |

Retryable failures that return a job to `QUEUED` keep the same MLflow run active.

Terminal status synchronization waits until pending parameters, metrics, and dataset records for the job have been successfully forwarded.

This ensures the MLflow run is not marked finished while submitted experiment data is still waiting for synchronization.

## Background Synchronization and Reliability

Parameter, metric, dataset, and terminal run-status synchronization are handled by a background loop in the Scribbles API.

The loop retries pending records in subsequent iterations when MLflow is unavailable or a request fails. Successful synchronization is acknowledged in PostgreSQL so already-synchronized records are not needlessly resubmitted.

PostgreSQL remains the source of truth throughout this process. MLflow is a downstream tracking system and is not required for workers to claim or execute jobs.

Delivery is best effort and acknowledgement-based. For operations where MLflow does not provide an idempotency key, a crash after MLflow accepts data but before PostgreSQL records the acknowledgement can result in duplicate history.

## Validated Integration

The MLflow integration has completed production end-to-end validation.

| Integration step | Result |
|---|---|
| MLflow experiment discovery | Validated |
| Run creation on worker claim | Validated |
| Scribbles job/run association | Validated |
| Worker and execution metadata tags | Validated |
| Job configuration parameter synchronization | Validated |
| Metric persistence in PostgreSQL | Validated |
| Background metric synchronization | Validated |
| Metric synchronization acknowledgement | Validated |
| Training dataset reporting | Validated |
| Evaluation dataset reporting | Validated |
| Full SHA256 provenance retained in PostgreSQL | Validated |
| Full SHA256 provenance attached to MLflow input tag | Validated |
| Dataset synchronization acknowledgement | Validated |
| Terminal status synchronization | Validated |
| Final MLflow status `FINISHED` | Validated |

Production dataset synchronization has been verified across multiple MNIST jobs. Both training and evaluation dataset records were successfully synchronized, and their full 64-character SHA256 fingerprints remained stored in PostgreSQL.

## Current Limitations and Next Steps

The core run, parameter, metric, dataset-provenance, and lifecycle synchronization paths are implemented and deployed.

The following capabilities remain future work:

- Model and checkpoint artifact uploads.
- Artifact management through Silo.
- Model versioning and registration.
- Automatic recovery and backfilling for historical jobs created before MLflow run association was available.
- Richer experiment comparisons through Scribbles Board.

The integration establishes MLflow as part of the normal Scribbles experiment lifecycle without making it a dependency for job execution.

---

# Scribbles Board

**Status: Deployed.**

Scribbles Board is the experiment management interface for Scribbles Cloud.

It is built on top of the Scribbles Cloud API as a separate Go / HTMX application.

The Board provides a dedicated interface for managing and inspecting training experiments rather than relying exclusively on external monitoring dashboards.

Its role is to provide a centralized interface for the experiment lifecycle.

The intended capabilities include:

- Platform overview.
- Job and experiment visibility.
- Training run inspection.
- Experiment comparisons.
- Worker and fleet visibility.
- Training metrics visualization.
- Artifact and checkpoint access.
- Job operations.

Scribbles Board is a separate application from the control plane. It does not replace the scheduler or directly execute workloads.

The Scribbles Cloud API remains responsible for job creation, scheduling, execution state, and the authoritative job lifecycle.

The Board consumes the API for platform and job information and uses a read-only MLflow integration to inspect experiment runs and results.

The next development stage focuses on deeper integration with Prometheus, Loki, MLflow, and artifact storage.

---

# Scribbles Intelligence

**Status: Architecture established; implementation ongoing.**

Scribbles Intelligence is a separate, opt-in Go service designed to analyze Scribbles Cloud training activity and generate human-readable reports.

Its purpose is to turn raw platform data into useful summaries.

Rather than introducing another control plane, Intelligence operates as a read-only analysis layer.

It collects information from existing services:

- Scribbles Cloud API.
- MLflow.
- Prometheus.

It computes training statistics, generates a structured report, and uses a locally hosted LLM to narrate the results.

## Architecture

```text
Scribbles API ─┐
               |
MLflow ────────┤
               |
Prometheus ────┤
               |
               v
    Scribbles Intelligence
            (Go)
               |
       Data Collectors
               |
       Statistics Engine
               |
       Structured Report
               |
          Local LLM
         llama-swap
               |
          Telegram
```

## Design Principles

Scribbles Intelligence follows several important design decisions:

1. It is a separate service.
2. It is opt-in rather than mandatory.
3. It is read-only.
4. It does not connect directly to PostgreSQL.
5. It does not create, cancel, or retry jobs.
6. It retrieves data through existing service APIs.
7. It uses a self-hosted LLM rather than an external AI API.

## Responsibilities

The service is intended to:

- Summarize training sessions.
- Analyze loss and accuracy progression.
- Compare experiment results.
- Identify training improvements and regressions.
- Summarize worker execution information.
- Produce structured reports.
- Deliver reports through Telegram.

## Notification Separation

Scribbles uses different delivery channels for different purposes.

| Service | Responsibility |
|---|---|
| ntfy | Operational alerts and immediate notifications |
| Telegram | Training summaries and intelligence reports |

The distinction is intentional.

ntfy tells you something happened to the session or infrastructure.

Scribbles Intelligence explains what happened and provides context.

The local LLM is used for narration and interpretation of computed statistics, not as a replacement for deterministic metric calculations.

---

# Observability

Monitoring and observability are important parts of the platform.

Scribbles uses a self-hosted observability stack.

| Component | Responsibility |
|---|---|
| Prometheus | Metrics collection |
| Grafana | Infrastructure dashboards |
| Loki | Centralized log aggregation |
| Alertmanager | Alert routing |
| ntfy | Operational notifications |
| MLflow | Experiment tracking |

Current monitoring covers:

- Host CPU and memory usage.
- GPU utilization.
- Kubernetes node and pod health.
- Job execution metrics.
- Worker availability.
- Android device health and battery information.

The next stage is to connect application-level metrics and logs more deeply with Scribbles Board.

The intended observability flow is:

```text
Compute Workers
      |
      ├── Host Metrics ──────> Prometheus
      |
      ├── GPU Metrics ───────> Prometheus
      |
      ├── Execution Logs ────> Loki
      |
      └── Job Metrics ───────> Scribbles API
                                  |
                                  v
                              PostgreSQL
                                  |
                                  v
                                MLflow
```

Grafana provides infrastructure visualization, while Scribbles Board focuses on experiment and workload management.

MLflow provides experiment-level metric history and run information.

---

# Artifact Management

Scribbles uses Silo as its S3-compatible object storage layer.

MLflow handles experiment tracking, while object storage provides a place for larger experiment outputs.

The intended artifact lifecycle is:

```text
Training Worker
      |
      v
Model / Checkpoint / Output
      |
      v
Artifact Upload
      |
      v
     Silo
      |
      v
MLflow / Scribbles Board
```

Artifact upload and checkpoint lifecycle integration remain development milestones.

The platform will eventually support:

- Model artifacts.
- Training checkpoints.
- Experiment outputs.
- Artifact inspection.
- Model version tracking.
- Persistent experiment storage.

---

# Current Infrastructure

Scribbles Cloud is developed and tested on a self-hosted homelab environment.

| Node | Hardware | Intended Role |
|---|---|---|
| `mallardhub` | Intel i7 + GTX 1060 3GB | Control plane, infrastructure, GPU training |
| `mallard-server2` | Intel i3 Gen 10 + GTX 1650 SUPER 4GB | Kubernetes GPU training / GPU pull worker |
| `mallard-server3` | Intel i7 + GTX 750 Ti 2GB | Experimental pull worker |
| `mallard-i7-mpc` | Intel i7-1060NG7 | CPU pull worker |
| `mallard-android-01` | Huawei Mate 20 Pro | Android edge worker |

The Android device runs Python through Termux without root access or container support.

Its integrated NumPy MNIST workload has been validated through the production HTTP pull-worker path.

GPU resources must not be allocated to Kubernetes and independent pull-worker execution simultaneously without explicit resource ownership.

---

# Project Structure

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
│   ├── integrations/
│   │   ├── mlflow.py
│   │   └── mlflow_sync.py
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
│   ├── __init__.py
│   ├── runner.py
│   └── trainers/
│       ├── mnist_mlp.py
│       ├── mnist_pytorch.py
│       └── mnist_data.py
│
├── tests/
├── migrate.sh
└── README.md
```

Scribbles Board and Scribbles Intelligence are separate applications with their own deployment and development lifecycles.

---

# Running Locally

Scribbles Cloud is currently an early-development project.

The following instructions describe the local API and pull-worker development setup.

## Requirements

- Python 3.14+
- `uv`
- PostgreSQL
- Kubernetes access for Kubernetes execution
- NVIDIA drivers and compatible GPU runtime for GPU workloads
- MLflow server for experiment tracking integration (optional)

## Environment Variables

Configure the application environment:

```env
DATABASE_URL=postgresql://user:password@localhost:5432/mallard
WORKER_TOKEN=your-worker-token
ENABLE_K8S_CONTROLLER=0
MLFLOW_URL=http://localhost:5000
```

`ENABLE_K8S_CONTROLLER=0` disables the Kubernetes controller, allowing the API and pull workers to be tested independently.

`MLFLOW_URL` configures the MLflow tracking server. When it is not configured, MLflow synchronization is disabled.

## Database Migrations

```bash
./migrate.sh
```

## Start the API

```bash
WORKER_TOKEN=your-worker-token \
uv run uvicorn app.main:app --port 8000
```

## Start a Pull Worker

In another terminal:

```bash
API_URL=http://localhost:8000 \
WORKER_TOKEN=your-worker-token \
WORKER_ID=laptop-test \
uv run python -m worker.main
```

## Inspect Registered Workers

```bash
curl http://localhost:8000/workers \
  -H "Authorization: Bearer your-worker-token"
```

## Inspect Worker Capacity

```bash
curl http://localhost:8000/workers/laptop-test/capacity \
  -H "Authorization: Bearer your-worker-token"
```

## Submit a Test Job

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

---

# Development Roadmap

Scribbles Cloud is actively evolving.

The roadmap distinguishes completed foundations from ongoing integration work.

| Phase | Area | Status |
|---|---|---|
| 1 | Job lifecycle, concurrency, retries and cancellation | Complete |
| 2 | Worker registry and communication | Complete |
| 3 | Python pull worker and worker protocol | Complete |
| 4 | Capability-aware scheduling and resource admission | Implemented |
| 5 | Android pull-worker integration | Validated |
| 6 | NumPy MNIST CPU training | Validated |
| 7 | PyTorch CUDA pull-worker training | Validated |
| 8 | Cross-hardware MNIST execution | Validated |
| 9 | Scribbles Board | Deployed; integration ongoing |
| 10 | MLflow experiment tracking | Deployed; run, parameter, metric, dataset and lifecycle sync validated |
| 11 | Silo object storage | Deployed; artifact lifecycle ongoing |
| 12 | Prometheus and Grafana monitoring | Deployed |
| 13 | Loki application log integration | In progress |
| 14 | Scribbles Intelligence | Architecture established |
| 15 | Full end-to-end platform validation | In progress |

## Upcoming Milestones

### 1. End-to-End Platform Integration

- Submit experiments through Scribbles Board.
- Validate scheduling and worker selection.
- Verify GPU and CPU execution.
- Verify MLflow run creation, parameter, metric, dataset, and lifecycle synchronization.
- Integrate artifact uploads into Silo.
- Connect centralized logs through Loki.
- Display experiment metrics and execution information in the Board.
- Verify the complete experiment lifecycle.

### 2. Scribbles Intelligence

- Implement API collectors.
- Implement MLflow collectors.
- Implement Prometheus collectors.
- Build deterministic training statistics.
- Generate structured reports.
- Integrate the locally hosted LLM through llama-swap.
- Deliver summaries through Telegram.
- Handle incomplete and failed experiments gracefully.

### 3. Scheduling and Resource Management

- Compare execution time and resource usage across hardware.
- Add CPU-load-aware resource admission.
- Improve capability detection.
- Expand queue fairness and scheduling policies.
- Validate resource ownership across Kubernetes and pull-worker execution.

### 4. Worker and Platform Reliability

- Add individual worker authentication credentials.
- Improve centralized logs and live execution views.
- Expand failure and recovery testing.
- Improve database backup and restoration validation.
- Add additional Android devices as experimental edge workers.
- Develop a native Go worker agent.

### 5. Future Platform Expansion

- Support additional CPU architectures.
- Support additional execution environments.
- Explore additional machine learning workloads.
- Expand artifact and checkpoint management.
- Improve experiment comparison and model management.

---

# Design Principles

Scribbles Cloud is guided by a few core principles.

**1. The control plane is independent of execution.**

Kubernetes is one execution backend, not the platform itself.

**2. Workers should be heterogeneous.**

Different operating systems, architectures, and execution environments should be able to participate.

**3. Hardware should be useful, not discarded.**

The platform should make it possible to combine GPUs, CPUs, mini PCs, and edge devices.

**4. Reliability matters.**

Worker failures, network interruptions, and interrupted jobs should be handled by the platform.

**5. Observability is part of the infrastructure.**

Execution, metrics, logs, and experiment history should be visible and traceable.

**6. Intelligence should be separated from orchestration.**

Analysis and reporting should not interfere with job scheduling or execution.

**7. Build the infrastructure, not just the interface.**

Scheduling, coordination, metrics, and resource management are important parts of the learning and engineering goals.

---

# Project Status

Scribbles Cloud is a working prototype under active development.

The platform currently includes:

- PostgreSQL-backed job management and lifecycle transitions.
- Kubernetes push execution and reconciliation.
- HTTP pull-worker registration and execution.
- Worker heartbeats and availability tracking.
- Capability-aware worker scheduling.
- Per-worker round-robin workload scheduling with FIFO ordering within workload types.
- Configurable per-worker concurrency limits.
- RAM-aware worker admission and memory reservations.
- GPU VRAM-aware admission and reservations.
- Worker capacity inspection through the API.
- Concurrent claim coordination and duplicate-claim prevention.
- Job retries and recovery.
- Worker ownership validation and cancellation.
- Idempotent metric ingestion and metrics APIs.
- NumPy-based MNIST MLP training through pull workers.
- PyTorch-based MNIST MLP training through CUDA-enabled pull workers.
- End-to-end CPU, CUDA, and Android MNIST training validation.
- Successful CUDA validation on both the NVIDIA GTX 1060 and GTX 1650 SUPER.
- Android / Termux pull-worker integration on an unrooted ARM64 device.
- PostgreSQL-backed metric persistence.
- Automatic MLflow run creation for claimed pull-worker jobs.
- MLflow worker and execution metadata tagging.
- PostgreSQL-to-MLflow parameter synchronization.
- Background PostgreSQL-to-MLflow metric synchronization.
- Worker-reported training and evaluation dataset provenance.
- Full SHA256 dataset fingerprints retained in PostgreSQL and MLflow input tags.
- Background dataset synchronization with acknowledgement and retry.
- MLflow terminal run status synchronization.
- Prometheus and Grafana infrastructure monitoring.
- Silo object storage infrastructure.
- A deployed Scribbles Board experiment management interface built on top of the Cloud API.
- A separate Scribbles Intelligence service architecture.

The platform has successfully validated the same MNIST MLP workload across four heterogeneous execution environments: two NVIDIA CUDA GPU workers, a Linux CPU worker using NumPy, and an Android / Termux edge worker using NumPy.

All four environments have completed end-to-end training runs through the shared HTTP pull-worker protocol, with epoch-level training and test metrics persisted in PostgreSQL.

The MLflow integration has completed production validation for run creation, execution metadata, parameter synchronization, metric synchronization, training and evaluation dataset provenance, and terminal run status synchronization. Dataset records for multiple MNIST jobs have been acknowledged by MLflow while retaining their full SHA256 fingerprints in PostgreSQL and custom MLflow input tags.

The next major milestone is integrating these components into one complete experiment lifecycle.

The goal is to move from independently working services toward a unified platform where workloads can be submitted, scheduled, executed, monitored, analyzed, and managed through a single ecosystem.

This is a long-term engineering project focused on understanding and building the foundations of a private heterogeneous compute platform.

---

**Scribbles Cloud**

*One platform. Different machines. Shared compute.*

---

## License

Copyright 2026 Mallard

Licensed under the Apache License, Version 2.0.

See [LICENSE](LICENSE) for details.
