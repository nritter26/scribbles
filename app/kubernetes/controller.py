import logging

from app.kubernetes.dispatcher import dispatch_once
from app.kubernetes.reconciler import reconcile_once

logger = logging.getLogger(__name__)

MAX_DISPATCH_PER_TICK = 10


def run_job_controller_loop(
    stop_event,
    connection_pool,
    interval: int = 5,
):
    logger.info("Mallard job controller started")

    while not stop_event.is_set():
        try:
            with connection_pool.connection() as conn:
                for _ in range(MAX_DISPATCH_PER_TICK):
                    if not dispatch_once(conn):
                        break
                reconcile_once(conn)

        except Exception:
            logger.exception("Job controller iteration failed")

        stop_event.wait(interval)

    logger.info("Mallard job controller stopped")
