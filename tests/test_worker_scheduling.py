from app.jobs.repository import create_job
from app.workers.repository import (
    claim_job_for_worker,
    upsert_worker,
)


def register_gpu_worker(conn, vram_mb=4096):
    return upsert_worker(
        conn,
        worker_id="test-gpu-worker",
        platform="linux",
        architecture="x86_64",
        runtime="python",
        agent_version="test",
        max_concurrent_jobs=2,
        available_memory_mb=8192,
        capabilities={
            "memory_mb": 16384,
            "job_types": ["mnist_mlp"],
            "accelerators": ["cuda"],
            "gpu": {
                "available_vram_mb": vram_mb,
            },
        },
        metadata={},
    )


def create_mnist_job(conn, vram_mb):
    return create_job(
        conn,
        config={"type": "mnist_mlp"},
        requirements={
            "accelerator": "cuda",
            "min_vram_mb": vram_mb,
        },
        execution_target="worker",
    )


def test_gpu_worker_claims_job_with_enough_vram(db_conn):
    register_gpu_worker(db_conn, vram_mb=4096)
    job = create_mnist_job(db_conn, vram_mb=3072)

    claimed = claim_job_for_worker(db_conn, "test-gpu-worker")

    assert claimed is not None
    assert claimed["job_id"] == job["job_id"]
    assert claimed["job_status"] == "RUNNING"


def test_gpu_worker_cannot_claim_job_with_insufficient_vram(db_conn):
    register_gpu_worker(db_conn, vram_mb=2048)
    create_mnist_job(db_conn, vram_mb=3072)

    claimed = claim_job_for_worker(db_conn, "test-gpu-worker")

    assert claimed is None


def test_cpu_worker_cannot_claim_cuda_job(db_conn):
    upsert_worker(
        db_conn,
        worker_id="test-cpu-worker",
        platform="linux",
        architecture="x86_64",
        runtime="python",
        agent_version="test",
        max_concurrent_jobs=2,
        available_memory_mb=8192,
        capabilities={
            "memory_mb": 16384,
            "job_types": ["mnist_mlp"],
        },
        metadata={},
    )

    create_mnist_job(db_conn, vram_mb=512)

    claimed = claim_job_for_worker(db_conn, "test-cpu-worker")

    assert claimed is None


def test_running_jobs_reserve_vram(db_conn):
    register_gpu_worker(db_conn, vram_mb=4096)

    first_job = create_mnist_job(db_conn, vram_mb=3000)
    second_job = create_mnist_job(db_conn, vram_mb=2000)

    first_claim = claim_job_for_worker(db_conn, "test-gpu-worker")

    assert first_claim["job_id"] == first_job["job_id"]

    second_claim = claim_job_for_worker(db_conn, "test-gpu-worker")

    assert second_claim is None
