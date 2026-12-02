import logging

from app.jobs import repository
from app.kubernetes.jobs import create_gpu_job

logger = logging.getLogger(__name__)


def dispatch_once(conn):
    job = repository.claim_job_for_submission(conn)

    if job is None:
        conn.commit()
        return False

    job_id = job["job_id"]
    config = job["config"]

    conn.commit()

    try:
        create_gpu_job(
            job_id=job_id,
            config=config,
        )

        logger.info("Submitted job %s to Kubernetes", job_id)
        return True

    except Exception as exc:
        logger.exception("Failed to submit job %s", job_id)

        try:
            repository.mark_job_failed(
                conn,
                job_id,
                str(exc),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            logger.exception(
                "Failed to update database status for job %s",
                job_id,
            )

        return False
