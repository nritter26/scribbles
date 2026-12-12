from psycopg.types.json import Jsonb


# CRUD

def create_job(
    conn,
    config: dict,
    requirements: dict,
    execution_target: str,
):
    return conn.execute(
        """
        INSERT INTO jobs (config, requirements, execution_target)
        VALUES (%s, %s, %s)
        RETURNING *
        """,
        (
            Jsonb(config),
            Jsonb(requirements),
            execution_target,
        ),
    ).fetchone()


def get_job(conn, job_id: int):
    return conn.execute(
        """
        SELECT *
        FROM jobs
        WHERE job_id = %s
        """,
        (job_id,),
    ).fetchone()


def save_mlflow_run_id(conn, job_id: int, run_id: str):
    return conn.execute(
        """
        UPDATE jobs
        SET mlflow_run_id = COALESCE(mlflow_run_id, %s),
            updated_at = NOW()
        WHERE job_id = %s
        RETURNING mlflow_run_id
        """,
        (run_id, job_id),
    ).fetchone()


def list_jobs(
    conn,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    return conn.execute(
        """
        SELECT *
        FROM jobs
        WHERE (
            %(status)s::job_status IS NULL
            OR job_status = %(status)s::job_status
        )
        ORDER BY created_at DESC
        LIMIT %(limit)s
        OFFSET %(offset)s
        """,
        {
            "status": status,
            "limit": limit,
            "offset": offset,
        },
    ).fetchall()


# Lifecycle

def claim_job_for_submission(conn):
    return conn.execute(
        """
        WITH next_job AS (
            SELECT job_id
            FROM jobs
            WHERE job_status = 'QUEUED'
            AND execution_target = 'kubernetes'
            AND (retry_after IS NULL OR retry_after <= NOW())
            ORDER BY created_at, job_id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        UPDATE jobs
        SET job_status = 'SUBMITTING',
            updated_at = NOW(),
            attempt = attempt + 1,
            retry_after = NULL
        FROM next_job
        WHERE jobs.job_id = next_job.job_id
        RETURNING jobs.*
        """
    ).fetchone()


def mark_job_submitting(conn, job_id: int):
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE jobs
            SET job_status = 'SUBMITTING',
                updated_at = NOW()
            WHERE job_id = %s
              AND job_status = 'QUEUED'
            RETURNING *
            """,
            (job_id,),
        )
        return cur.fetchone()


def mark_job_running(conn, job_id: int):
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'RUNNING',
            started_at = NOW(),
            updated_at = NOW()
        WHERE job_id = %s
          AND job_status = 'SUBMITTING'
        RETURNING *
        """,
        (job_id,),
    ).fetchone()


def mark_job_succeeded(conn, job_id: int):
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'SUCCEEDED',
            started_at = COALESCE(started_at, now()),
            finished_at = now(),
            updated_at = NOW()
        WHERE job_id = %s
          AND job_status IN ('SUBMITTING', 'RUNNING')
        RETURNING *
        """,
        (job_id,),
    ).fetchone()


def mark_worker_job_succeeded(conn, job_id: int, worker_id: str):
    """Complete a job only if it is still owned by this worker"""
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'SUCCEEDED',
            finished_at = NOW(),
            updated_at = NOW()
        WHERE job_id = %s
          AND worker_id = %s
          AND job_status = 'RUNNING'
        RETURNING *
        """,
        (job_id, worker_id),
    ).fetchone()


def mark_worker_job_failed(
    conn,
    job_id: int,
    worker_id: str,
    error: str,
):
    """Fail a job only if it is still owned by this worker"""
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'FAILED',
            error = %s,
            finished_at = NOW(),
            updated_at = NOW()
        WHERE job_id = %s
          AND worker_id = %s
          AND job_status = 'RUNNING'
        RETURNING *
        """,
        (error, job_id, worker_id),
    ).fetchone()


def mark_job_failed(conn, job_id: int, error: str):
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'FAILED',
            error = %s,
            finished_at = now(),
            updated_at = NOW()
        WHERE job_id = %s
          AND job_status IN ('SUBMITTING', 'RUNNING')
        RETURNING *
        """,
        (error, job_id),
    ).fetchone()


def mark_job_cancelled(conn, job_id: int):
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'CANCELLED',
            finished_at = NOW(),
            updated_at = NOW()
        WHERE job_id = %s
          AND (
              job_status = 'QUEUED'
              OR (
                  job_status = 'RUNNING'
                  AND worker_id IS NOT NULL
              )
          )
        RETURNING *
        """,
        (job_id,),
    ).fetchone()


def touch_job_submission(conn, job_id: int):
    """Refresh the recovery/startup timer for a SUBMITTING job"""
    return conn.execute(
        """
        UPDATE jobs
        SET updated_at = NOW()
        WHERE job_id = %s
          AND job_status = 'SUBMITTING'
        RETURNING job_id
        """,
        (job_id,),
    ).fetchone()


RETRY_BACKOFF_BASE_S = 30
RETRY_BACKOFF_CAP_S = 600


def _requeue_or_fail(
    conn,
    job_id: int,
    error: str,
    worker_id: str | None = None,
):
    """Shared retry transition for infrastructure and worker failures"""

    row = conn.execute(
        """
        UPDATE jobs
        SET job_status = CASE
                WHEN attempt < max_attempts
                THEN 'QUEUED'::job_status
                ELSE 'FAILED'::job_status
            END,
            error = %(error)s,
            worker_id = CASE WHEN attempt < max_attempts
                             THEN NULL ELSE worker_id END,
            assigned_at = CASE WHEN attempt < max_attempts
                               THEN NULL ELSE assigned_at END,
            started_at = CASE WHEN attempt < max_attempts
                              THEN NULL ELSE started_at END,
            finished_at = CASE WHEN attempt < max_attempts
                                THEN NULL ELSE NOW() END,
            retry_after = CASE
                WHEN attempt < max_attempts
                THEN NOW() + make_interval(
                    secs => LEAST(
                        %(base)s::int * power(2, attempt - 1),
                        %(cap)s::int
                    )
                )
                ELSE NULL
            END,
            updated_at = NOW()
        WHERE job_id = %(job_id)s
          AND job_status IN ('SUBMITTING', 'RUNNING')
          AND (
              %(worker_id)s::text IS NULL
              OR (
                  worker_id = %(worker_id)s
                  AND job_status = 'RUNNING'
              )
          )
        RETURNING *
        """,
        {
            "job_id": job_id,
            "error": error,
            "worker_id": worker_id,
            "base": RETRY_BACKOFF_BASE_S,
            "cap": RETRY_BACKOFF_CAP_S,
        },
    ).fetchone()

    if row is not None and row["job_status"] == "QUEUED":
        conn.execute(
            "DELETE FROM metrics WHERE job_id = %s",
            (job_id,),
        )

    return row


def requeue_or_fail_job(conn, job_id: int, error: str):
    """Infrastructure failure retry"""
    return _requeue_or_fail(conn, job_id, error)


def requeue_or_fail_worker_job(
    conn,
    job_id: int,
    worker_id: str,
    error: str,
):
    """Worker failure retry, restricted to the current job owner"""
    return _requeue_or_fail(conn, job_id, error, worker_id)


def list_reconcilable_jobs(conn):
    return conn.execute(
        """
        SELECT *
        FROM jobs
        WHERE job_status IN ('SUBMITTING', 'RUNNING')
        AND worker_id IS NULL
        ORDER BY created_at
        """
    ).fetchall()


def list_metrics(
    conn,
    job_id: int,
    key: str | None = None,
    after_id: int | None = None,
    limit: int = 1000,
):
    return conn.execute(
        """
        SELECT metric_id, key, step, ts, value
        FROM metrics
        WHERE job_id = %(job_id)s
          AND (%(key)s::text IS NULL OR key = %(key)s::text)
          AND (%(after_id)s::bigint IS NULL OR metric_id > %(after_id)s::bigint)
        ORDER BY metric_id
        LIMIT %(limit)s
        """,
        {
            "job_id": job_id,
            "key": key,
            "after_id": after_id,
            "limit": limit,
        },
    ).fetchall()


def list_pending_mlflow_status_jobs(conn, limit: int = 100):
    return conn.execute(
        """
        SELECT
            job_id,
            mlflow_run_id,
            job_status
        FROM jobs
        WHERE mlflow_run_id IS NOT NULL
          AND mlflow_status_synced_at IS NULL
          AND mlflow_params_synced_at IS NOT NULL
          AND job_status IN ('SUCCEEDED', 'FAILED', 'CANCELLED')
          AND NOT EXISTS (
              SELECT 1
              FROM metrics m
              WHERE m.job_id = jobs.job_id
                AND m.mlflow_synced_at IS NULL
          )
          AND NOT EXISTS (
              SELECT 1
              FROM job_datasets d
              WHERE d.job_id = jobs.job_id
                AND d.mlflow_synced_at IS NULL
          )
        ORDER BY updated_at
        LIMIT %s
        """,
        (limit,),
    ).fetchall()


def mark_job_mlflow_status_synced(conn, job_id: int):
    conn.execute(
        """
        UPDATE jobs
        SET mlflow_status_synced_at = NOW()
        WHERE job_id = %s
          AND mlflow_status_synced_at IS NULL
        """,
        (job_id,),
    )


def list_pending_mlflow_params(conn, limit: int = 100):
    return conn.execute(
        """
        SELECT
            job_id,
            mlflow_run_id,
            config
        FROM jobs
        WHERE mlflow_run_id IS NOT NULL
          AND mlflow_params_synced_at IS NULL
        ORDER BY created_at, job_id
        LIMIT %s
        """,
        (limit,),
    ).fetchall()


def mark_job_mlflow_params_synced(conn, job_id: int):
    conn.execute(
        """
        UPDATE jobs
        SET mlflow_params_synced_at = NOW()
        WHERE job_id = %s
          AND mlflow_params_synced_at IS NULL
        """,
        (job_id,),
    )
