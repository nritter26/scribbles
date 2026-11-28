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
