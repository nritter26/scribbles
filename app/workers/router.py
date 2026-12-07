import hmac
import logging
import os

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from app.database import get_conn
from app.jobs import repository as jobs_repo
from app.jobs.schemas import JobResponse
from app.workers import repository as workers_repo
from app.workers.schemas import (
    JobFailure,
    MetricBatch,
    WorkerRegister,
    WorkerResponse,
)

logger = logging.getLogger(__name__)


def verify_worker(authorization: str = Header(default="")):
    expected = os.environ.get("WORKER_TOKEN", "")
    token = authorization.removeprefix("Bearer ").strip()
    if not expected or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="invalid worker token")


router = APIRouter(
    prefix="/workers",
    tags=["workers"],
    dependencies=[Depends(verify_worker)],
)


def _owned_job(conn, worker_id: str, job_id: int):
    job = jobs_repo.get_job(conn, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    if job["worker_id"] != worker_id:
        raise HTTPException(status_code=409, detail="job belongs to another worker")
    return job


@router.post("/register", response_model=WorkerResponse)
def register(payload: WorkerRegister, conn=Depends(get_conn)):
    row = workers_repo.upsert_worker(
        conn,
        payload.worker_id,
        payload.platform,
        payload.architecture,
        payload.runtime,
        payload.agent_version,
        payload.capabilities,
        payload.metadata,
    )
    for job in workers_repo.requeue_orphaned_jobs_of_worker(
        conn, payload.worker_id
    ):
        logger.warning(
            "job %s: worker %s restarted -> %s (attempt %s/%s)",
            job["job_id"], payload.worker_id, job["job_status"],
            job["attempt"], job["max_attempts"],
        )
    conn.commit()
    return row


@router.post("/{worker_id}/heartbeat", status_code=status.HTTP_204_NO_CONTENT)
def heartbeat(worker_id: str, conn=Depends(get_conn)):
    if workers_repo.touch_worker(conn, worker_id) is None:
        raise HTTPException(status_code=404, detail="unknown worker, register first")
    conn.commit()


@router.post(
    "/{worker_id}/claim",
    response_model=JobResponse,
    responses={204: {"description": "no job available"}},
)
def claim(worker_id: str, conn=Depends(get_conn)):
    if workers_repo.touch_worker(conn, worker_id) is None:
        raise HTTPException(status_code=404, detail="unknown worker, register first")
    job = workers_repo.claim_job_for_worker(conn, worker_id)
    conn.commit()
    if job is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return job


@router.post("/{worker_id}/jobs/{job_id}/complete", response_model=JobResponse)
def complete(worker_id: str, job_id: int, conn=Depends(get_conn)):
    _owned_job(conn, worker_id, job_id)

    row = jobs_repo.mark_worker_job_succeeded(
        conn, job_id, worker_id
    )

    if row is None:
        raise HTTPException(status_code=409, detail="job is not running")

    conn.commit()
    return row


@router.post("/{worker_id}/jobs/{job_id}/fail", response_model=JobResponse)
def fail(
    worker_id: str,
    job_id: int,
    body: JobFailure,
    conn=Depends(get_conn),
):
    row = jobs_repo.requeue_or_fail_worker_job(
        conn,
        job_id,
        worker_id,
        body.error,
    )

    if row is None:
        raise HTTPException(
            status_code=409,
            detail="job is not running or worker ownership was lost",
        )

    conn.commit()

    if row["job_status"] == "QUEUED":
        logger.warning(
            "job %s failed on worker %s; retry scheduled "
            "(attempt %s/%s, retry_after=%s)",
            job_id,
            worker_id,
            row["attempt"],
            row["max_attempts"],
            row["retry_after"],
        )
    else:
        logger.error(
            "job %s permanently failed on worker %s "
            "(attempt %s/%s)",
            job_id,
            worker_id,
            row["attempt"],
            row["max_attempts"],
        )

    return row


@router.post(
    "/{worker_id}/jobs/{job_id}/metrics",
    status_code=status.HTTP_204_NO_CONTENT,
)
def post_metrics(
    worker_id: str, job_id: int, batch: MetricBatch, conn=Depends(get_conn)
):
    job = _owned_job(conn, worker_id, job_id)
    if job["job_status"] != "RUNNING":
        raise HTTPException(status_code=409, detail="job is not running")
    workers_repo.insert_metrics(
        conn, job_id, [(p.key, p.step, p.value) for p in batch.metrics]
    )
    conn.commit()


@router.get("/{worker_id}/jobs/{job_id}/status")
def get_worker_job_status(
    worker_id: str,
    job_id: int,
    conn=Depends(get_conn),
):
    job = _owned_job(conn, worker_id, job_id)
    return {"job_status": job["job_status"]}
