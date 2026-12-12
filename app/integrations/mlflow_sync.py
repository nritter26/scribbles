import logging
from collections import defaultdict
from threading import Event

from app.jobs import repository as jobs_repo
from app.workers import repository as workers_repo
from app.integrations.mlflow import MLflowClient

logger = logging.getLogger(__name__)


STATUS_MAP = {
    "SUCCEEDED": "FINISHED",
    "FAILED": "FAILED",
    "CANCELLED": "KILLED",
}


def build_mlflow_params(config: dict | None) -> dict:
    """Convert scalar job configuration values into MLflow parameters."""
    if not isinstance(config, dict):
        return {}

    return {
        key: value
        for key, value in config.items()
        if key != "type"
        and value is not None
        and isinstance(value, (str, int, float, bool))
    }


def sync_once(pool, client: MLflowClient) -> None:
    if not client.enabled:
        return

    # Fetch jobs with pending MLflow parameters.
    with pool.connection() as conn:
        pending_params = jobs_repo.list_pending_mlflow_params(conn)

    for job in pending_params:
        params = build_mlflow_params(job["config"])

        try:
            if params:
                client.log_batch(
                    job["mlflow_run_id"],
                    params=params,
                )

            with pool.connection() as conn:
                jobs_repo.mark_job_mlflow_params_synced(
                    conn,
                    job["job_id"],
                )

            logger.info(
                "Synced %s parameters for job %s to MLflow",
                len(params),
                job["job_id"],
            )

        except Exception:
            logger.exception(
                "Failed to sync parameters for job %s",
                job["job_id"],
            )

    # Fetch pending metrics. Close the DB transaction before HTTP calls.
    with pool.connection() as conn:
        pending = workers_repo.list_pending_mlflow_metrics(conn)

    grouped = defaultdict(list)

    for row in pending:
        grouped[row["mlflow_run_id"]].append(row)

    # Forward metrics, acknowledging only successful batches.
    for run_id, rows in grouped.items():
        metrics = [
            {
                "key": row["key"],
                "value": row["value"],
                "step": row["step"],
                "timestamp": row["timestamp"],
            }
            for row in rows
        ]

        try:
            client.log_batch(run_id, metrics=metrics)

            with pool.connection() as conn:
                workers_repo.mark_metrics_mlflow_synced(
                    conn,
                    [row["metric_id"] for row in rows],
                )

            logger.info(
                "Synced %s metrics to MLflow run %s",
                len(rows),
                run_id,
            )

        except Exception:
            logger.exception(
                "Failed to sync metrics to MLflow run %s",
                run_id,
            )

    # Fetch datasets that have not yet been synced to MLflow.
    with pool.connection() as conn:
        pending_datasets = workers_repo.list_pending_mlflow_datasets(conn)

    grouped_datasets = defaultdict(list)

    for row in pending_datasets:
        grouped_datasets[row["mlflow_run_id"]].append(row)

    # Forward datasets to MLflow, acknowledging only successful batches.
    for run_id, rows in grouped_datasets.items():
        datasets = [
            {
                "name": row["name"],
                "digest": row["digest"],
                "source_type": row["source_type"],
                "source": row["source"],
                "dataset_schema": row["dataset_schema"],
                "dataset_profile": row["dataset_profile"],
                "context": row["context"],
            }
            for row in rows
        ]

        try:
            client.log_inputs(run_id, datasets)

            with pool.connection() as conn:
                workers_repo.mark_job_datasets_mlflow_synced(
                    conn,
                    [row["dataset_id"] for row in rows],
                )

            logger.info(
                "Synced %s datasets to MLflow run %s",
                len(rows),
                run_id,
            )

        except Exception:
            logger.exception(
                "Failed to sync datasets to MLflow run %s",
                run_id,
            )

    # Fetch terminal jobs that have no pending metrics or datasets.
    with pool.connection() as conn:
        jobs = jobs_repo.list_pending_mlflow_status_jobs(conn)

    for job in jobs:
        status = STATUS_MAP.get(job["job_status"])

        if not status:
            continue

        try:
            client.update_run(job["mlflow_run_id"], status)

            with pool.connection() as conn:
                jobs_repo.mark_job_mlflow_status_synced(
                    conn,
                    job["job_id"],
                )

            logger.info(
                "Synced job %s status to MLflow: %s",
                job["job_id"],
                status,
            )

        except Exception:
            logger.exception(
                "Failed to sync job %s status to MLflow",
                job["job_id"],
            )


def run_mlflow_sync_loop(
    stop_event: Event,
    pool,
    interval: int = 10,
) -> None:
    client = MLflowClient()

    if not client.enabled:
        logger.warning("MLflow sync disabled: MLFLOW_URL is not configured")
        return

    logger.info("MLflow sync loop started")

    while not stop_event.is_set():
        try:
            sync_once(pool, client)
        except Exception:
            logger.exception("MLflow sync iteration failed")

        stop_event.wait(interval)

    logger.info("MLflow sync loop stopped")
