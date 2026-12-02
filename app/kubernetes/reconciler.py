from kubernetes.client.rest import ApiException

from app.jobs import repository
from app.kubernetes.client import get_batch_api
from app.kubernetes.jobs import NAMESPACE

import logging

logger = logging.getLogger(__name__)

def get_job_state(k8s_job):
    status = k8s_job.status

    conditions = status.conditions or []

    for condition in conditions:
        if condition.status != "True":
            continue

        if condition.type == "Complete":
            return "SUCCEEDED", None

        if condition.type == "Failed":
            error = condition.message or condition.reason or "Kubernetes Job failed"
            return "FAILED", error

    if status.active and status.active > 0:
        return "RUNNING", None

    return None, None


def reconcile_once(conn):
    # fetch database records
    jobs = repository.list_reconcilable_jobs(conn)

    # end the SELECT transaction before making Kubernetes API calls
    conn.commit()

    if not jobs:
        return

    batch_api = get_batch_api()

    for db_job in jobs:
        job_id = db_job["job_id"]
        job_name = f"mallard-job-{job_id}"

        try:
            k8s_job = batch_api.read_namespaced_job(
                name=job_name,
                namespace=NAMESPACE,
            )

        except ApiException as exc:
            if exc.status == 404:
                # submission may not have reached Kubernetes yet
                continue

            raise

        state, error = get_job_state(k8s_job)

        if state == "RUNNING":
            updated = repository.mark_job_running(conn, job_id)

        elif state == "SUCCEEDED":
            updated = repository.mark_job_succeeded(conn, job_id)

        elif state == "FAILED":
            updated = repository.mark_job_failed(
                conn,
                job_id,
                error,
            )

        else:
            continue

        if updated:
            conn.commit()

def run_reconciliation_loop(
    stop_event,
    connection_pool,
    interval: int = 5,
):
    logger.info("Job reconciliation loop started")

    while not stop_event.is_set():
        try:
            with connection_pool.connection() as conn:
                reconcile_once(conn)

        except Exception:
            logger.exception("Job reconciliation failed")

        stop_event.wait(interval)

    logger.info("Job reconciliation loop stopped")
