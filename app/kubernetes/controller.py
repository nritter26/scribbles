import logging

from app.jobs import repository
from app.kubernetes.dispatcher import dispatch_once
from app.kubernetes.jobs import create_gpu_job
from app.kubernetes.reconciler import reconcile_once

logger = logging.getLogger(__name__)

def run_job_controller_loop(
    stop_event,
    connection_pool,
    interval: int = 5,
):
    logger.info("Mallard job controller started")

    while not stop_event.is_set():
        try:
            with connection_pool.connection() as conn:
                dispatch_once(conn)
                reconcile_once(conn)

        except Exception:
            logger.exception("Job controller interation failed")

        stop_event.wait(interval)

    logger.info("Mallard job controller has stopped")
