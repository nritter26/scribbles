import logging
from threading import Event

from app.workers import repository

logger = logging.getLogger(__name__)


def run_reaper_loop(stop_event: Event, pool, interval: int = 15, stale_seconds: int = 60):
    while not stop_event.wait(interval):
        try:
            with pool.connection() as conn:
                for job in repository.fail_jobs_of_lost_workers(conn, stale_seconds):
                    logger.warning("failed job %s: worker %s lost", job["job_id"], job["worker_id"])
        except Exception:
            logger.exception("reaper iteration failed")
