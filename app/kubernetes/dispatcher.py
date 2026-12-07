import logging

from app.jobs import repository
from app.kubernetes.jobs import (
    KubernetesSubmissionUnknown,
    create_gpu_job,
)

logger = logging.getLogger(__name__)


def _record(conn, fn, *args):
    try:
        fn(conn, *args)
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Failed to update database status")


def dispatch_once(conn) -> bool:
    """Claim and submit one job. Returns True if the caller should keep
    draining, False if the queue is empty or Kubernetes looks unhealthy"""
    job = repository.claim_job_for_submission(conn)

    if job is None:
        conn.commit()
        return False

    job_id, config, attempt = job["job_id"], job["config"], job["attempt"]
    conn.commit()

    try:
        create_gpu_job(job_id=job_id, config=config, attempt=attempt)
        logger.info("Submitted job %s (attempt %s) to Kubernetes", job_id, attempt)
        return True

    except ValueError as exc:
        logger.error("Job %s has an invalid config: %s", job_id, exc)
        _record(conn, repository.mark_job_failed, job_id, str(exc))
        return True

    except KubernetesSubmissionUnknown as exc:
        logger.warning(
            "Submission outcome for job %s (attempt %s) is unknown: %s. "
            "Leaving job in SUBMITTING for reconciliation.",
            job_id,
            attempt,
            exc,
        )
        return False

    except Exception as exc:
        logger.exception("Submission of job %s failed", job_id)
        _record(
            conn,
            repository.requeue_or_fail_job,
            job_id,
            f"submission failed: {exc}",
        )
        return False
