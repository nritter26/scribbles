from app.jobs import repository

SUPPORTED_TYPES = {"gpu_demo", "fake"}


def submit_job(conn, config: dict):
    job_type = config.get("type")

    if job_type not in SUPPORTED_TYPES:
        raise ValueError(f"Unsupported job type: {job_type}")

    db_job = repository.create_job(conn, config)
    conn.commit()

    return db_job
