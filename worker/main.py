import subprocess
import logging
import os
import platform
import socket
import threading
import time
from concurrent.futures import (
    FIRST_COMPLETED,
    ThreadPoolExecutor,
    wait,
)

import httpx

from worker.artifacts import ArtifactSink
from worker.runner import run_job, JobCancelled, JobOwnershipLost
from dotenv import load_dotenv
load_dotenv()

API_URL = os.environ["API_URL"]
WORKER_ID = os.environ.get("WORKER_ID", socket.gethostname())

WORKER_TOKEN = os.environ.get("WORKER_TOKEN", "")
HEADERS = {"Authorization": f"Bearer {WORKER_TOKEN}"}

POLL_S = 5
HEARTBEAT_S = 15

MAX_CONCURRENT_JOBS = int(
    os.environ.get("MAX_CONCURRENT_JOBS", "1")
)

if not 1 <= MAX_CONCURRENT_JOBS <= 64:
    raise ValueError("MAX_CONCURRENT_JOBS must be between 1 and 64")


log = logging.getLogger("worker")


def get_memory_info() -> tuple[int, int]:
    """Return total and available physical memory in MB."""

    try:
        values = {}

        with open("/proc/meminfo") as meminfo:
            for line in meminfo:
                key, value = line.split(":", 1)

                if key in ("MemTotal", "MemAvailable"):
                    values[key] = int(value.strip().split()[0])

        total = values["MemTotal"] // 1024
        available = values["MemAvailable"] // 1024

        return total, available

    except (OSError, ValueError, KeyError):
        try:
            page_size = os.sysconf("SC_PAGE_SIZE")
            total_pages = os.sysconf("SC_PHYS_PAGES")
            available_pages = os.sysconf("SC_AVPHYS_PAGES")

            total = (page_size * total_pages) // (1024 * 1024)
            available = (page_size * available_pages) // (1024 * 1024)

            return total, available

        except (ValueError, OSError, AttributeError):
            return 0, 0


def get_torch_cuda_info() -> dict | None:
    """Return CUDA device information only when PyTorch can use CUDA"""
    try:
        import torch

        if not torch.cuda.is_available():
            return None

        device = torch.cuda.current_device()
        properties = torch.cuda.get_device_properties(device)
        free_memory, total_memory = torch.cuda.mem_get_info(device)

        return {
            "name": properties.name,
            "device_count": torch.cuda.device_count(),
            "vram_mb": total_memory // (1024 * 1024),
            "available_vram_mb": free_memory // (1024 * 1024),
        }

    except (ImportError, RuntimeError, AssertionError) as exc:
        log.info("PyTorch CUDA unavailable: %s", exc)
        return None


def get_capabilities() -> dict:
    total_memory, _ = get_memory_info()

    capabilities = {
        "job_types": ["fake", "mnist_mlp"],
        "accelerators": ["cpu"],
        "memory_mb": total_memory,
    }

    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )

        name, total_vram, available_vram = (
            value.strip()
            for value in result.stdout.strip().splitlines()[0].split(",", 2)
        )

        capabilities["gpu"] = {
            "name": name,
            "vram_mb": int(total_vram),
            "available_vram_mb": int(available_vram),
        }

    except (
        FileNotFoundError,
        subprocess.TimeoutExpired,
        subprocess.CalledProcessError,
        IndexError,
        ValueError,
    ):
        log.info("NVIDIA GPU not detected")

    cuda_info = get_torch_cuda_info()

    if cuda_info is not None:
        capabilities["accelerators"].append("cuda")
        capabilities["cuda"] = cuda_info

        log.info(
            "CUDA available: %s (%d device(s))",
            cuda_info["name"],
            cuda_info["device_count"],
        )

    return capabilities


def get_available_vram_mb() -> int | None:
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )

        return int(result.stdout.strip().splitlines()[0])

    except (
        FileNotFoundError,
        subprocess.TimeoutExpired,
        subprocess.CalledProcessError,
        IndexError,
        ValueError,
    ):
        return None


def heartbeat_loop():
    with httpx.Client(
        base_url=API_URL,
        headers=HEADERS,
        timeout=10,
    ) as client:
        while True:
            try:
                _, available_memory = get_memory_info()

                client.post(
                    f"/workers/{WORKER_ID}/heartbeat",
                    json={
                        "available_memory_mb": available_memory,
                        "available_vram_mb": get_available_vram_mb(),
                    },
                ).raise_for_status()

            except httpx.HTTPError:
                log.warning("heartbeat failed")

            time.sleep(HEARTBEAT_S)


class MetricSink:
    def __init__(
        self,
        client: httpx.Client,
        job_id: int,
        max_batch: int = 50,
        flush_every: float = 1.0,
    ):
        self.client = client
        self.job_id = job_id
        self.max_batch = max_batch
        self.flush_every = flush_every
        self.buf: list[dict] = []
        self.last = time.monotonic()

    def add(self, metric: dict) -> None:
        self.buf.append({
            "key": metric["key"],
            "step": metric["step"],
            "value": metric["value"],
        })

        if (
            len(self.buf) >= self.max_batch
            or time.monotonic() - self.last >= self.flush_every
        ):
            self.flush()

    def flush(self) -> None:
        self.last = time.monotonic()

        if not self.buf:
            return

        batch = self.buf[:500]

        try:
            response = self.client.post(
                f"/workers/{WORKER_ID}/jobs/{self.job_id}/metrics",
                json={"metrics": batch},
            )

            if response.status_code in (409, 422):
                log.warning(
                    "metrics rejected (%s), dropping %d points",
                    response.status_code,
                    len(batch),
                )
                del self.buf[:len(batch)]
                return

            response.raise_for_status()
            del self.buf[:len(batch)]

        except httpx.HTTPError:
            log.warning(
                "metric flush failed for job %s, %d buffered",
                self.job_id,
                len(self.buf),
            )

            if len(self.buf) > 5000:
                del self.buf[:len(self.buf) - 5000]


class DatasetSink:
    def __init__(self, client: httpx.Client, job_id: int):
        self.client = client
        self.job_id = job_id

    def add(self, dataset: dict) -> None:
        response = self.client.post(
            f"/workers/{WORKER_ID}/jobs/{self.job_id}/datasets",
            json=dataset,
        )

        response.raise_for_status()

        log.info(
            "reported dataset %s (%s) for job %s",
            dataset["name"],
            dataset["context"],
            self.job_id,
        )


def check_job_status(client: httpx.Client, job_id: int) -> str:
    """Return RUNNING, CANCELLED, or LOST"""

    try:
        response = client.get(
            f"/workers/{WORKER_ID}/jobs/{job_id}/status"
        )

        if response.status_code in (404, 409):
            return "LOST"

        response.raise_for_status()

        status = response.json()["job_status"]

        if status == "CANCELLED":
            return "CANCELLED"

        if status != "RUNNING":
            return "LOST"

        return "RUNNING"

    except httpx.HTTPError:
        log.warning(
            "job %s status check failed; retrying",
            job_id,
        )
        return "RUNNING"


def execute_job(client: httpx.Client, job: dict) -> None:
    """Execute and report one job."""

    job_id = job["job_id"]
    sink = MetricSink(client, job_id)
    dataset_sink = DatasetSink(client, job_id)
    artifact_sink = ArtifactSink(client, WORKER_ID, job_id)

    log.info("starting job %s", job_id)

    try:
        code, error = run_job(
            job,
            on_metric=sink.add,
            on_dataset=dataset_sink.add,
            on_artifact=artifact_sink.add,
            check_status=lambda: check_job_status(client, job_id),
        )

        # Flush remaining metrics before reporting completion
        for _ in range(3):
            if not sink.buf:
                break
            sink.flush()

        if code == 0:
            response = client.post(
                f"/workers/{WORKER_ID}/jobs/{job_id}/complete"
            )
        else:
            response = client.post(
                f"/workers/{WORKER_ID}/jobs/{job_id}/fail",
                json={"error": error[-2000:]},
            )

        if response.status_code == 409:
            log.warning(
                "job %s completion rejected; ownership or state changed",
                job_id,
            )
        else:
            response.raise_for_status()

        log.info(
            "job %s finished with exit code %s",
            job_id,
            code,
        )

    except JobCancelled:
        log.info("job %s cancelled; trainer terminated", job_id)

    except JobOwnershipLost:
        log.warning(
            "job %s ownership lost; trainer terminated",
            job_id,
        )

    except Exception as exc:
        log.exception("job %s crashed", job_id)

        try:
            response = client.post(
                f"/workers/{WORKER_ID}/jobs/{job_id}/fail",
                json={"error": str(exc)[:4000]},
            )

            if response.status_code != 409:
                response.raise_for_status()

        except httpx.HTTPError:
            log.exception(
                "could not report failure for job %s",
                job_id,
            )


def register_worker(client: httpx.Client) -> None:
    total_memory, available_memory = get_memory_info()
    response = client.post(
    "/workers/register",
    json={
        "worker_id": WORKER_ID,
        "platform": platform.system().lower(),
        "architecture": platform.machine().lower(),
        "runtime": "python-subprocess",
        "agent_version": "0.3",
        "max_concurrent_jobs": MAX_CONCURRENT_JOBS,
        "available_memory_mb": available_memory,
        "capabilities": get_capabilities(),
        "metadata": {},
    },
)

    response.raise_for_status()

    log.info(
        "registered worker %s with concurrency limit %d",
        WORKER_ID,
        MAX_CONCURRENT_JOBS,
    )


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    with httpx.Client(
        base_url=API_URL,
        headers=HEADERS,
        timeout=10,
    ) as client:

        register_worker(client)

        threading.Thread(
            target=heartbeat_loop,
            daemon=True,
        ).start()

        active_jobs = set()

        log.info(
            "worker started: %s (max concurrent jobs: %d)",
            WORKER_ID,
            MAX_CONCURRENT_JOBS,
        )

        with ThreadPoolExecutor(
            max_workers=MAX_CONCURRENT_JOBS,
            thread_name_prefix="mallard-job",
        ) as executor:

            while True:
                # Collect completed jobs
                completed = {
                    future
                    for future in active_jobs
                    if future.done()
                }

                for future in completed:
                    active_jobs.remove(future)

                    # Surface unexpected errors from executor tasks
                    try:
                        future.result()
                    except Exception:
                        log.exception("unexpected job executor error")

                # Wait for a slot if all workers are busy
                if len(active_jobs) >= MAX_CONCURRENT_JOBS:
                    completed, _ = wait(
                        active_jobs,
                        timeout=POLL_S,
                        return_when=FIRST_COMPLETED,
                    )

                    for future in completed:
                        active_jobs.remove(future)

                        try:
                            future.result()
                        except Exception:
                            log.exception("unexpected job executor error")

                    continue

                # Claim another job
                try:
                    response = client.post(
                        f"/workers/{WORKER_ID}/claim"
                    )

                    if response.status_code == 204:
                        time.sleep(POLL_S)
                        continue

                    response.raise_for_status()
                    job = response.json()

                except httpx.HTTPError:
                    log.exception("claim failed")
                    time.sleep(POLL_S)
                    continue

                job_id = job["job_id"]

                log.info(
                    "claimed job %s (%d/%d slots occupied)",
                    job_id,
                    len(active_jobs) + 1,
                    MAX_CONCURRENT_JOBS,
                )

                future = executor.submit(
                    execute_job,
                    client,
                    job,
                )

                active_jobs.add(future)


if __name__ == "__main__":
    main()
