import logging
import os
from datetime import datetime, timezone

from kubernetes.client.rest import ApiException

from app.jobs import repository
from app.kubernetes.client import get_batch_api
from app.kubernetes.jobs import (
    NAMESPACE,
    KubernetesSubmissionUnknown,
    create_gpu_job,
    delete_gpu_job,
    k8s_job_name,
)

logger = logging.getLogger(__name__)

SUBMIT_GRACE_S = 60
# How long a Job may sit without a ready pod (no GPU, image pull, unschedulable)
START_TIMEOUT_S = int(os.getenv("JOB_START_TIMEOUT_S", str(15 * 60)))


def _age_s(db_job) -> float:
    # requires updated_at to be timestamptz (timezone-aware)
    return (datetime.now(timezone.utc) - db_job["updated_at"]).total_seconds()

def _refresh_submission(conn, job_id):
    updated = repository.touch_job_submission(conn, job_id)
    if updated:
        conn.commit()


def _handle_missing(conn, db_job):
    """Recover when the Kubernetes Job for the current attempt is missing"""
    job_id = db_job["job_id"]

    if db_job["job_status"] == "RUNNING":
        updated = repository.requeue_or_fail_job(
            conn, job_id, "kubernetes job disappeared"
        )

        if updated:
            conn.commit()
        return

    # SUBMITTING: allow the original dispatcher time to finish
    if _age_s(db_job) < SUBMIT_GRACE_S:
        return

    attempt = db_job["attempt"]

    try:
        create_gpu_job(
            job_id=job_id,
            config=db_job["config"],
            attempt=attempt,
        )

    except ValueError as exc:
        logger.error(
            "Job %s has an invalid config during recovery: %s",
            job_id,
            exc,
        )
        updated = repository.mark_job_failed(conn, job_id, str(exc))
        if updated:
            conn.commit()
        return

    except KubernetesSubmissionUnknown as exc:
        logger.warning(
            "Recovery outcome for job %s attempt %s is unknown: %s",
            job_id,
            attempt,
            exc,
        )
        _refresh_submission(conn, job_id)
        return

    except ApiException as exc:
        # Permanent Kubernetes client errors should not leave a job stuck
        # in SUBMITTING forever. Rate limits and timeouts remain retryable
        if (
            exc.status is not None
            and 400 <= exc.status < 500
            and exc.status not in (408, 409, 429)
        ):
            error = f"Kubernetes rejected job submission: {exc}"
            logger.error("Job %s recovery failed permanently: %s", job_id, exc)

            updated = repository.mark_job_failed(conn, job_id, error)
            if updated:
                conn.commit()
            return

        logger.warning(
            "Temporary Kubernetes error recovering job %s: %s",
            job_id,
            exc,
        )
        _refresh_submission(conn, job_id)
        return

    except Exception:
        logger.exception("Recovery of job %s failed", job_id)
        _refresh_submission(conn, job_id)
        return

    logger.warning(
        "Recovered Kubernetes Job %s (attempt %s)",
        job_id,
        attempt,
    )
    _refresh_submission(conn, job_id)


def get_job_state(k8s_job):
    """Map a k8s Job status to (state, error). state None = not started yet"""
    status = k8s_job.status

    for condition in status.conditions or []:
        if condition.status != "True":
            continue
        if condition.type == "Complete":
            return "SUCCEEDED", None
        if condition.type == "Failed":
            error = condition.message or condition.reason or "Kubernetes Job failed"
            return "FAILED", error

    # `ready` counts pods that are actually running. `active` also counts
    # Pending pods, so it's only a fallback for clusters without `ready`
    ready = getattr(status, "ready", None)
    if ready is not None:
        if ready > 0:
            return "RUNNING", None
    elif status.active and status.active > 0:
        return "RUNNING", None

    return None, None


def _handle_not_started(conn, db_job):
    """Job exists but has no running pod yet. Give up if it takes too long"""
    if db_job["job_status"] != "SUBMITTING" or _age_s(db_job) < START_TIMEOUT_S:
        return

    job_id = db_job["job_id"]
    logger.warning("Job %s did not start within %ss", job_id, START_TIMEOUT_S)
    delete_gpu_job(job_id, db_job["attempt"])
    updated = repository.requeue_or_fail_job(
        conn, job_id, f"did not start within {START_TIMEOUT_S}s"
    )
    if updated:
        conn.commit()


def _reconcile_job(conn, batch_api, db_job):
    job_id = db_job["job_id"]
    job_name = k8s_job_name(job_id, db_job["attempt"])

    try:
        k8s_job = batch_api.read_namespaced_job(name=job_name, namespace=NAMESPACE)
    except ApiException as exc:
        if exc.status != 404:
            logger.error("Reading k8s job %s failed: %s", job_name, exc.status)
            return
        _handle_missing(conn, db_job)
        return

    state, error = get_job_state(k8s_job)

    if state == "RUNNING":
        updated = repository.mark_job_running(conn, job_id)
    elif state == "SUCCEEDED":
        updated = repository.mark_job_succeeded(conn, job_id)
    elif state == "FAILED":
        updated = repository.mark_job_failed(conn, job_id, error)
    else:
        _handle_not_started(conn, db_job)
        return

    if updated:
        conn.commit()


def reconcile_once(conn):
    jobs = repository.list_reconcilable_jobs(conn)

    # end the SELECT transaction before making Kubernetes API calls
    conn.commit()

    if not jobs:
        return

    batch_api = get_batch_api()

    for db_job in jobs:
        try:
            _reconcile_job(conn, batch_api, db_job)
        except Exception:
            # one bad job must not block the rest of the pass
            conn.rollback()
            logger.exception("Reconciling job %s failed", db_job["job_id"])
