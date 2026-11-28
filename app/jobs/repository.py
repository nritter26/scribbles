from psycopg.types.json import Jsonb


def create_job(conn, config: dict) -> dict:
    return conn.execute(
        "INSERT INTO jobs (config) VALUES (%s) RETURNING *",
        (Jsonb(config),),
    ).fetchone()


def get_job(conn, job_id: int) -> dict | None:
    return conn.execute(
        "SELECT * FROM jobs WHERE job_id = %s",
        (job_id,),
    ).fetchone()


def list_jobs(conn, status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
    return conn.execute(
        "SELECT * FROM jobs "
        "WHERE (%(status)s::job_status IS NULL OR job_status = %(status)s::job_status) "
        "ORDER BY created_at DESC "
        "LIMIT %(limit)s OFFSET %(offset)s",
        {"status": status, "limit": limit, "offset": offset},
    ).fetchall()

def finish_job(
    conn, job_id: int, status: str, error: str | None = None
) -> dict[str, Any] | None:
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = %(status)s::job_status,
            error = %(error)s,
            finished_at = now()
        WHERE job_id = %(job_id)s
          AND job_status = 'RUNNING'
        RETURNING *
        """,
        {"status": status, "error": error, "job_id": job_id},
    ).fetchone()

def fail_stale_running(conn) -> int:
    cur = conn.execute(
        """
        UPDATE jobs
        SET job_status = 'FAILED',
            error = 'worker restarted',
            finished_at = now()
        WHERE job_status = 'RUNNING'
        """
    )
    return cur.rowcount

def claim_next_job(conn) -> dict[str, Any] | None:
    return conn.execute(
        """
        UPDATE jobs
        SET job_status = 'RUNNING', started_at = now()
        WHERE job_id = (
            SELECT job_id FROM jobs
            WHERE job_status = 'QUEUED'
            ORDER BY created_at, job_id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        RETURNING *
        """
    ).fetchone()
