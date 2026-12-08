import os
from uuid import uuid4

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import sql
from psycopg.rows import dict_row

from app.jobs.repository import create_job
from app.workers.repository import claim_job_for_worker, upsert_worker


load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")


@pytest.fixture
def pg_schema():
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL is not configured")

    schema = f"test_worker_queue_{uuid4().hex}"
    created = False

    try:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(
                sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema))
            )
            created = True

            conn.execute(
                sql.SQL("SET search_path TO {}").format(
                    sql.Identifier(schema)
                )
            )

            conn.execute("""
                CREATE TYPE job_status AS ENUM (
                    'QUEUED',
                    'SUBMITTING',
                    'RUNNING',
                    'SUCCEEDED',
                    'FAILED',
                    'CANCELLED'
                )
            """)

            conn.execute("""
                CREATE TABLE workers (
                    worker_id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    architecture TEXT NOT NULL,
                    runtime TEXT NOT NULL,
                    agent_version TEXT,
                    max_concurrent_jobs INTEGER NOT NULL DEFAULT 1,
                    available_memory_mb INTEGER NOT NULL DEFAULT 0,
                    resource_reported_at TIMESTAMPTZ,
                    capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
                    last_claimed_job_type TEXT,
                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)

            conn.execute("""
                CREATE TABLE jobs (
                    job_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    job_status job_status NOT NULL DEFAULT 'QUEUED',
                    config JSONB NOT NULL DEFAULT '{}'::jsonb,
                    requirements JSONB NOT NULL DEFAULT '{}'::jsonb,
                    execution_target TEXT NOT NULL DEFAULT 'worker',
                    worker_id TEXT REFERENCES workers(worker_id),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    assigned_at TIMESTAMPTZ,
                    started_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ,
                    attempt INTEGER NOT NULL DEFAULT 0,
                    retry_after TIMESTAMPTZ
                )
            """)

        yield schema

    finally:
        if created:
            with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
                conn.execute(
                    sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                        sql.Identifier(schema)
                    )
                )


def connect_to_schema(schema):
    conn = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    conn.execute(
        sql.SQL("SET search_path TO {}").format(sql.Identifier(schema))
    )
    return conn


def register_worker(
    conn,
    worker_id,
    *,
    accelerators=None,
    vram_mb=None,
    memory_mb=16384,
    available_memory_mb=8192,
    max_concurrent_jobs=4,
    job_types=None,
):
    capabilities = {
        "memory_mb": memory_mb,
        "job_types": job_types or ["mnist_mlp"],
    }

    if accelerators is not None:
        capabilities["accelerators"] = accelerators

    if vram_mb is not None:
        capabilities["gpu"] = {
            "available_vram_mb": vram_mb,
        }

    return upsert_worker(
        conn,
        worker_id=worker_id,
        platform="linux",
        architecture="x86_64",
        runtime="python",
        agent_version="test",
        max_concurrent_jobs=max_concurrent_jobs,
        available_memory_mb=available_memory_mb,
        capabilities=capabilities,
        metadata={},
    )


def create_mnist_job(conn, requirements=None):
    return create_job(
        conn,
        config={"type": "mnist_mlp"},
        requirements=requirements or {},
        execution_target="worker",
    )


def create_workload_job(conn, workload_type, requirements=None):
    return create_job(
        conn,
        config={"type": workload_type},
        requirements=requirements or {},
        execution_target="worker",
    )


def test_cpu_skips_cuda_job_and_claims_compatible_job(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(conn, "cpu-worker")

        cuda_job = create_mnist_job(
            conn,
            {"accelerator": "cuda", "min_vram_mb": 1024},
        )
        cpu_job = create_mnist_job(conn)

        claimed = claim_job_for_worker(conn, "cpu-worker")

        assert claimed is not None
        assert claimed["job_id"] == cpu_job["job_id"]

        cuda = conn.execute(
            "SELECT job_status FROM jobs WHERE job_id = %s",
            (cuda_job["job_id"],),
        ).fetchone()

        assert cuda["job_status"] == "QUEUED"


def test_gpu_can_claim_cuda_job_skipped_by_cpu(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(conn, "cpu-worker")
        register_worker(
            conn,
            "gpu-worker",
            accelerators=["cuda"],
            vram_mb=4096,
        )

        cuda_job = create_mnist_job(
            conn,
            {"accelerator": "cuda", "min_vram_mb": 1024},
        )
        create_mnist_job(conn)

        cpu_claim = claim_job_for_worker(conn, "cpu-worker")
        gpu_claim = claim_job_for_worker(conn, "gpu-worker")

        assert cpu_claim is not None
        assert cpu_claim["job_id"] != cuda_job["job_id"]

        assert gpu_claim is not None
        assert gpu_claim["job_id"] == cuda_job["job_id"]


def test_insufficient_ram_does_not_block_eligible_job(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(
            conn,
            "low-memory-worker",
            available_memory_mb=1024,
        )

        constrained_job = create_mnist_job(
            conn,
            {"min_memory_mb": 2048},
        )
        eligible_job = create_mnist_job(
            conn,
            {"min_memory_mb": 512},
        )

        claimed = claim_job_for_worker(conn, "low-memory-worker")

        assert claimed is not None
        assert claimed["job_id"] == eligible_job["job_id"]

        constrained = conn.execute(
            "SELECT job_status FROM jobs WHERE job_id = %s",
            (constrained_job["job_id"],),
        ).fetchone()

        assert constrained["job_status"] == "QUEUED"


def test_insufficient_vram_does_not_block_eligible_job(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(
            conn,
            "small-gpu-worker",
            accelerators=["cuda"],
            vram_mb=1024,
        )

        constrained_job = create_mnist_job(
            conn,
            {"accelerator": "cuda", "min_vram_mb": 2048},
        )
        eligible_job = create_mnist_job(
            conn,
            {"accelerator": "cuda", "min_vram_mb": 512},
        )

        claimed = claim_job_for_worker(conn, "small-gpu-worker")

        assert claimed is not None
        assert claimed["job_id"] == eligible_job["job_id"]

        constrained = conn.execute(
            "SELECT job_status FROM jobs WHERE job_id = %s",
            (constrained_job["job_id"],),
        ).fetchone()

        assert constrained["job_status"] == "QUEUED"


def test_worker_claims_oldest_eligible_job(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(
            conn,
            "gpu-worker",
            accelerators=["cuda"],
            vram_mb=4096,
        )

        first_job = create_mnist_job(
            conn,
            {"accelerator": "cuda", "min_vram_mb": 512},
        )
        second_job = create_mnist_job(
            conn,
            {"accelerator": "cuda", "min_vram_mb": 512},
        )

        claimed = claim_job_for_worker(conn, "gpu-worker")

        assert claimed is not None
        assert claimed["job_id"] == first_job["job_id"]
        assert claimed["job_id"] != second_job["job_id"]


def test_worker_rotates_between_eligible_workload_types(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(
            conn,
            "worker-1",
            job_types=["mnist_mlp", "gpu_demo"],
        )

        mnist_1 = create_workload_job(conn, "mnist_mlp")
        mnist_2 = create_workload_job(conn, "mnist_mlp")

        gpu_1 = create_workload_job(conn, "gpu_demo")
        gpu_2 = create_workload_job(conn, "gpu_demo")

        expected_order = [
            mnist_1["job_id"],
            gpu_1["job_id"],
            mnist_2["job_id"],
            gpu_2["job_id"],
        ]

        actual_order = []

        for _ in range(4):
            claimed = claim_job_for_worker(conn, "worker-1")

            assert claimed is not None
            actual_order.append(claimed["job_id"])

        assert actual_order == expected_order
