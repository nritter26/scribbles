import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import sql
from psycopg.rows import dict_row

from app.jobs.repository import create_job
from app.workers.repository import (
    claim_job_for_worker,
    upsert_worker,
)


load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")


@pytest.fixture
def pg_schema():
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL is not configured")

    schema = f"test_worker_claims_{uuid4().hex}"
    created = False

    try:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(
                sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema))
            )
            created = True

            conn.execute(
                sql.SQL("SET search_path TO {}").format(sql.Identifier(schema))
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


def register_gpu_worker(
    conn,
    worker_id,
    max_concurrent_jobs=2,
    vram_mb=4096,
):
    return upsert_worker(
        conn,
        worker_id=worker_id,
        platform="linux",
        architecture="x86_64",
        runtime="python",
        agent_version="test",
        max_concurrent_jobs=max_concurrent_jobs,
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


def create_mnist_job(conn, vram_mb=1024):
    return create_job(
        conn,
        config={"type": "mnist_mlp"},
        requirements={
            "accelerator": "cuda",
            "min_vram_mb": vram_mb,
        },
        execution_target="worker",
    )


def test_one_job_is_claimed_by_only_one_worker(pg_schema):
    worker_ids = ["worker-a", "worker-b"]

    with connect_to_schema(pg_schema) as conn:
        for worker_id in worker_ids:
            register_gpu_worker(conn, worker_id)

        job = create_mnist_job(conn)

    claim_barrier = Barrier(2)

    def claim(worker_id):
        with connect_to_schema(pg_schema) as conn:
            result = claim_job_for_worker(conn, worker_id)

            # Keep the transaction open until both workers have attempted
            # the claim. This makes the contention overlap
            claim_barrier.wait(timeout=10)

            return result["job_id"] if result else None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, worker_ids))

    claimed_ids = [job_id for job_id in results if job_id is not None]

    assert len(claimed_ids) == 1
    assert claimed_ids[0] == job["job_id"]


def test_two_workers_claim_two_distinct_jobs(pg_schema):
    worker_ids = ["worker-a", "worker-b"]

    with connect_to_schema(pg_schema) as conn:
        for worker_id in worker_ids:
            register_gpu_worker(conn, worker_id)

        jobs = [
            create_mnist_job(conn),
            create_mnist_job(conn),
        ]

    claim_barrier = Barrier(2)

    def claim(worker_id):
        with connect_to_schema(pg_schema) as conn:
            result = claim_job_for_worker(conn, worker_id)

            # Hold the claimed row lock until both claims have completed
            claim_barrier.wait(timeout=10)

            return result["job_id"] if result else None

    with ThreadPoolExecutor(max_workers=2) as executor:
        claimed_ids = list(executor.map(claim, worker_ids))

    assert all(job_id is not None for job_id in claimed_ids)
    assert len(set(claimed_ids)) == 2
    assert set(claimed_ids) == {job["job_id"] for job in jobs}


def test_concurrent_claims_respect_worker_concurrency_limit(pg_schema):
    worker_id = "worker-a"

    with connect_to_schema(pg_schema) as conn:
        register_gpu_worker(
            conn,
            worker_id,
            max_concurrent_jobs=1,
        )

        create_mnist_job(conn)
        create_mnist_job(conn)

    start_barrier = Barrier(2)

    def claim():
        start_barrier.wait(timeout=10)

        with connect_to_schema(pg_schema) as conn:
            result = claim_job_for_worker(conn, worker_id)
            return result["job_id"] if result else None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: claim(), range(2)))

    claimed_ids = [job_id for job_id in results if job_id is not None]

    assert len(claimed_ids) == 1


def test_concurrent_claims_respect_vram_reservations(pg_schema):
    worker_id = "worker-a"

    with connect_to_schema(pg_schema) as conn:
        register_gpu_worker(
            conn,
            worker_id,
            max_concurrent_jobs=2,
            vram_mb=4096,
        )

        create_mnist_job(conn, vram_mb=3000)
        create_mnist_job(conn, vram_mb=3000)

    start_barrier = Barrier(2)

    def claim():
        start_barrier.wait(timeout=10)

        with connect_to_schema(pg_schema) as conn:
            result = claim_job_for_worker(conn, worker_id)
            return result["job_id"] if result else None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: claim(), range(2)))

    claimed_ids = [job_id for job_id in results if job_id is not None]

    # One 3000 MB job fits; two would exceed the worker's 4096 MB VRAM
    assert len(claimed_ids) == 1
