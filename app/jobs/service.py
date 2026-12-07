from app.jobs import repository

# Must match the configs accepted in app.jobs.schemas.JobConfig
SUPPORTED_TYPES = {"fake", "gpu_demo", "mnist_mlp"}


def submit_job(conn, config: dict):
    job_type = config.get("type")

    if job_type not in SUPPORTED_TYPES:
        raise ValueError(f"Unsupported job type: {job_type}")

    db_job = repository.create_job(conn, config)
    conn.commit()

    return db_job
