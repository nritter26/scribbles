import logging
from threading import Event

from app.workers import repository

logger = logging.getLogger(__name__)


def run_reaper_loop(stop_event: Event, pool, interval: int = 15, stale_seconds: int = 60):
    while not stop_event.wait(interval):
        try:
            with pool.connection() as conn:
                for job in repository.requeue_jobs_of_lost_workers(conn, stale_seconds):
                    logger.warning(
                        "job %s: %s -> %s (attempt %s/%s)",
                        job["job_id"], job["error"], job["job_status"],
                        job["attempt"], job["max_attempts"],
                    )
        except Exception:
            logger.exception("reaper iteration failed")
