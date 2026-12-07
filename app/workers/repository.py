from psycopg.types.json import Jsonb

def upsert_worker(conn, worker_id, platform, architecture, runtime,
                  agent_version, capabilities, metadata):
    return conn.execute(
        """
        INSERT INTO workers (worker_id, platform, architecture, runtime,
                             agent_version, capabilities, metadata)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (worker_id) DO UPDATE
        SET platform = EXCLUDED.platform,
            architecture = EXCLUDED.architecture,
            runtime = EXCLUDED.runtime,
            agent_version = EXCLUDED.agent_version,
            capabilities = EXCLUDED.capabilities,
            metadata = EXCLUDED.metadata,
            last_seen_at = NOW(),
            updated_at = NOW()
        RETURNING *
        """,
        (worker_id, platform, architecture, runtime, agent_version,
         Jsonb(capabilities), Jsonb(metadata)),
    ).fetchone()


def touch_worker(conn, worker_id: str):
    return conn.execute(
        """
        UPDATE workers SET last_seen_at = NOW(), updated_at = NOW()
        WHERE worker_id = %s
        RETURNING worker_id
        """,
        (worker_id,),
    ).fetchone()


def claim_job_for_worker(conn, worker_id: str):
    return conn.execute(
        """
        WITH next_job AS (
            SELECT job_id FROM jobs
            WHERE job_status = 'QUEUED'
            ORDER BY created_at, job_id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        UPDATE jobs
        SET job_status = 'RUNNING',
            worker_id = %s,
            assigned_at = NOW(),
            started_at = NOW(),
            updated_at = NOW()
        FROM next_job
        WHERE jobs.job_id = next_job.job_id
        RETURNING jobs.*
        """,
        (worker_id,),
    ).fetchone()


def fail_jobs_of_lost_workers(conn, stale_seconds: int = 60):
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'FAILED', error = 'worker lost',
            finished_at = NOW(), updated_at = NOW()
        FROM workers w
        WHERE jobs.worker_id = w.worker_id
          AND jobs.job_status = 'RUNNING'
          AND w.last_seen_at < NOW() - make_interval(secs => %s)
        RETURNING jobs.*
        """,
        (stale_seconds,),
    ).fetchall()


def insert_metrics(conn, job_id: int, points: list[tuple[str, int, float]]):
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO metrics (job_id, key, step, value)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (job_id, key, step) DO NOTHING
            """,
            [(job_id, key, step, value) for key, step, value in points],
        )
