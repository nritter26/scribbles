import os

from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock, local
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.jobs import repository
from app.kubernetes import dispatcher


@pytest.fixture
def pg_schema():
    if not DATABASE_URL:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL concurrency tests")

    schema = f"test_dispatch_{uuid4().hex}"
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
                CREATE TABLE jobs (
                    job_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    job_status job_status NOT NULL DEFAULT 'QUEUED',
                    config JSONB NOT NULL DEFAULT '{}'::jsonb,
                    requirements JSONB NOT NULL DEFAULT '{}'::jsonb,
                    execution_target TEXT NOT NULL DEFAULT 'worker'
                        CHECK (execution_target IN ('worker', 'kubernetes')),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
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


def seed_jobs(schema, count):
    with connect_to_schema(schema) as conn:
        conn.execute(
            """
            INSERT INTO jobs (config, execution_target)
            SELECT
                '{"type": "gpu_demo"}'::jsonb,
                'kubernetes'
            FROM generate_series(1, %s)
            """,
            (count,),
        )


def test_concurrent_claims_skip_locked_rows(pg_schema):
    worker_count = 8
    seed_jobs(pg_schema, worker_count)

    # Keep each transaction open until every worker has claimed a row
    # This forces the claims to overlap while their row locks are held
    claim_barrier = Barrier(worker_count)

    def claim_one(_):
        with connect_to_schema(pg_schema) as conn:
            conn.execute("SET LOCAL lock_timeout = '5s'")

            job = repository.claim_job_for_submission(conn)
            assert job is not None

            claim_barrier.wait(timeout=10)

            return job["job_id"]

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        claimed_ids = list(executor.map(claim_one, range(worker_count)))

    assert len(claimed_ids) == worker_count
    assert len(set(claimed_ids)) == worker_count


def test_concurrent_dispatchers_submit_each_job_once(
    pg_schema,
    monkeypatch,
):
    worker_count = 8
    job_count = 80

    seed_jobs(pg_schema, job_count)

    # Synchronize the first submission from every dispatcher so they
    # are all active concurrently before they continue draining the queue
    first_wave = Barrier(worker_count)
    thread_state = local()

    submitted = []
    submitted_lock = Lock()

    def fake_create_gpu_job(*, job_id, config, attempt):
        with submitted_lock:
            submitted.append((job_id, attempt))

        if not getattr(thread_state, "first_submission_seen", False):
            thread_state.first_submission_seen = True
            first_wave.wait(timeout=15)

    monkeypatch.setattr(
        dispatcher,
        "create_gpu_job",
        fake_create_gpu_job,
    )

    def run_dispatcher(_):
        with connect_to_schema(pg_schema) as conn:
            while dispatcher.dispatch_once(conn):
                pass

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        list(executor.map(run_dispatcher, range(worker_count)))

    submitted_ids = [job_id for job_id, _ in submitted]

    assert len(submitted_ids) == job_count
    assert len(set(submitted_ids)) == job_count
    assert all(attempt == 1 for _, attempt in submitted)

    with connect_to_schema(pg_schema) as conn:
        stats = conn.execute("""
            SELECT
                COUNT(*) FILTER (
                    WHERE job_status = 'SUBMITTING'
                ) AS submitting,
                COUNT(*) FILTER (
                    WHERE job_status = 'QUEUED'
                ) AS queued,
                COUNT(*) FILTER (
                    WHERE attempt = 1
                ) AS attempted_once
            FROM jobs
        """).fetchone()

    assert stats["submitting"] == job_count
    assert stats["queued"] == 0
    assert stats["attempted_once"] == job_count
