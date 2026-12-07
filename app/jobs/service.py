from app.jobs import repository

# Must match the configs accepted in app.jobs.schemas.JobConfig
SUPPORTED_TYPES = {"fake", "gpu_demo", "mnist_mlp"}


def submit_job(
    conn,
    config: dict,
    requirements: dict | None = None,
    execution_target: str | None = None,
):
    job_type = config.get("type")

    if job_type not in SUPPORTED_TYPES:
        raise ValueError(f"Unsupported job type: {job_type}")

    if execution_target is None:
        execution_target = (
            "kubernetes" if job_type == "gpu_demo" else "worker"
        )

    if execution_target not in {"worker", "kubernetes"}:
        raise ValueError(f"Unsupported execution target: {execution_target}")

    if execution_target == "kubernetes" and job_type != "gpu_demo":
        raise ValueError(
            f"Kubernetes backend does not support job type: {job_type}"
        )

    requirements = dict(requirements or {})

    if requirements.get("accelerator") is None:
        requirements["accelerator"] = (
            "cuda" if execution_target == "kubernetes" else "cpu"
        )

    db_job = repository.create_job(
        conn,
        config,
        requirements,
        execution_target,
    )
    conn.commit()

    return db_job
