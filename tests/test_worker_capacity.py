import os
from uuid import uuid4

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg.rows import dict_row

from app.workers.repository import get_worker_capacity, upsert_worker


load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")


@pytest.fixture
def pg_schema():
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL is not configured")

    schema = f"test_worker_capacity_{uuid4().hex}"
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


def register_worker(
    conn,
    worker_id,
    *,
    max_concurrent_jobs=2,
    available_memory_mb=8192,
    vram_mb=None,
):
    capabilities = {
        "memory_mb": 16384,
        "job_types": ["mnist_mlp"],
        "accelerators": ["cpu"],
    }

    if vram_mb is not None:
        capabilities["accelerators"].append("cuda")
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


def create_running_job(
    conn,
    worker_id,
    *,
    memory_mb=0,
    vram_mb=0,
):
    return conn.execute(
        """
        INSERT INTO jobs (
            job_status,
            worker_id,
            requirements,
            assigned_at,
            started_at
        )
        VALUES (
            'RUNNING',
            %s,
            %s,
            NOW(),
            NOW()
        )
        RETURNING job_id
        """,
        (
            worker_id,
            Jsonb({
                "min_memory_mb": memory_mb,
                "min_vram_mb": vram_mb,
            }),
        ),
    ).fetchone()


def test_idle_worker_capacity(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(
            conn,
            "worker-a",
            max_concurrent_jobs=2,
            available_memory_mb=8192,
            vram_mb=4096,
        )

    with connect_to_schema(pg_schema) as conn:
        capacity = get_worker_capacity(conn, "worker-a")

    assert capacity["status"] == "ONLINE"
    assert capacity["running_jobs"] == 0
    assert capacity["max_concurrent_jobs"] == 2

    assert capacity["total_memory_mb"] == 16384
    assert capacity["reported_available_memory_mb"] == 8192
    assert capacity["reserved_memory_mb"] == 0
    assert capacity["schedulable_memory_mb"] == 8192

    assert capacity["reported_available_vram_mb"] == 4096
    assert capacity["reserved_vram_mb"] == 0
    assert capacity["schedulable_vram_mb"] == 4096


def test_running_jobs_reduce_schedulable_capacity(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(
            conn,
            "worker-a",
            max_concurrent_jobs=3,
            available_memory_mb=8192,
            vram_mb=4096,
        )

        create_running_job(
            conn,
            "worker-a",
            memory_mb=2048,
            vram_mb=1024,
        )

        create_running_job(
            conn,
            "worker-a",
            memory_mb=1024,
            vram_mb=512,
        )

    with connect_to_schema(pg_schema) as conn:
        capacity = get_worker_capacity(conn, "worker-a")

    assert capacity["running_jobs"] == 2

    assert capacity["reserved_memory_mb"] == 3072
    assert capacity["schedulable_memory_mb"] == 5120

    assert capacity["reserved_vram_mb"] == 1536
    assert capacity["schedulable_vram_mb"] == 2560


def test_cpu_worker_has_no_vram_capacity(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(conn, "cpu-worker")

    with connect_to_schema(pg_schema) as conn:
        capacity = get_worker_capacity(conn, "cpu-worker")

    assert capacity["reported_available_vram_mb"] is None
    assert capacity["reserved_vram_mb"] == 0
    assert capacity["schedulable_vram_mb"] is None
    assert capacity["accelerators"] == ["cpu"]


def test_only_jobs_assigned_after_resource_report_are_reserved(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        register_worker(
            conn,
            "worker-a",
            available_memory_mb=8192,
            vram_mb=4096,
        )

        create_running_job(
            conn,
            "worker-a",
            memory_mb=2048,
            vram_mb=1024,
        )

        conn.execute(
            """
            UPDATE jobs
            SET assigned_at = (
                SELECT resource_reported_at - INTERVAL '1 minute'
                FROM workers
                WHERE worker_id = 'worker-a'
            )
            WHERE worker_id = 'worker-a'
            """
        )

    with connect_to_schema(pg_schema) as conn:
        capacity = get_worker_capacity(conn, "worker-a")

    assert capacity["running_jobs"] == 1
    assert capacity["reserved_memory_mb"] == 0
    assert capacity["schedulable_memory_mb"] == 8192
    assert capacity["reserved_vram_mb"] == 0
    assert capacity["schedulable_vram_mb"] == 4096


def test_unknown_worker_returns_none(pg_schema):
    with connect_to_schema(pg_schema) as conn:
        capacity = get_worker_capacity(conn, "does-not-exist")

    assert capacity is None
