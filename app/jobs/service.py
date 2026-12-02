from app.jobs import repository
from app.kubernetes.jobs import create_gpu_job


SUPPORTED_TYPES = {"gpu_demo"}


def submit_job(conn, config: dict):
    job_type = config.get("type")

    if job_type not in SUPPORTED_TYPES:
        raise ValueError(f"Unsupported job type: {job_type}")

    # create database record
    db_job = repository.create_job(conn, config)
    job_id = db_job["job_id"]

    conn.commit()

    # transition QUEUED -> SUBMITTING
    updated = repository.mark_job_submitting(conn, job_id)

    if updated is None:
        conn.rollback()
        raise RuntimeError(f"Could not claim job {job_id} for submission")

    conn.commit()

    # submit to kubernetes
    try:
        create_gpu_job(
            job_id=job_id,
            config=config,
        )

    except Exception as exc:
        repository.mark_job_failed(
            conn,
            job_id,
            str(exc),
        )
        conn.commit()
        raise RuntimeError(
            f"Kubernetes submission failed for job {job_id}: {exc}"
        ) from exc

    # return the latest database record
    return repository.get_job(conn, job_id)


