import hmac
import logging
import os

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Response,
    status,
)

from app.database import get_conn
from app.jobs import repository as jobs_repo
from app.jobs.schemas import JobResponse
from app.workers import repository as workers_repo
from app.workers.schemas import (
    JobFailure,
    MetricBatch,
    WorkerRegister,
    WorkerResponse,
    WorkerListItem,
    WorkerDetailResponse,
    WorkerCapacityResponse,
    WorkerHeartbeat,
    DatasetReport
)
from app.integrations.mlflow import MLflowClient, MLflowError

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


def _ensure_mlflow_run(conn, job: dict):
    if job.get("mlflow_run_id"):
        return job["mlflow_run_id"]

    client = MLflowClient()

    if not client.enabled:
        return None

    try:
        experiment_id = client.get_or_create_experiment("Scribbles")

        worker = workers_repo.get_worker(conn, job["worker_id"])

        config = job.get("config") or {}
        requirements = job.get("requirements") or {}

        tags = {
            "scribbles.job_id": job["job_id"],
            "scribbles.job_type": config.get("type", "unknown"),
            "scribbles.worker_id": job["worker_id"],
            "scribbles.execution_target": job.get(
                "execution_target", "worker"
            ),
            "scribbles.attempt": job.get("attempt", 1),
        }

        if worker:
            tags.update({
                "scribbles.platform": worker["platform"],
                "scribbles.architecture": worker["architecture"],
                "scribbles.runtime": worker["runtime"],
            })

        if requirements.get("accelerator"):
            tags["scribbles.accelerator"] = requirements["accelerator"]

        run_id = client.create_run(
            experiment_id=experiment_id,
            run_name=f"job-{job['job_id']}-{config.get('type', 'unknown')}",
            tags=tags,
        )

        saved = jobs_repo.save_mlflow_run_id(
            conn,
            job["job_id"],
            run_id,
        )

        conn.commit()

        return saved["mlflow_run_id"]

    except Exception:
        conn.rollback()
        logger.exception(
            "job %s: could not create MLflow run; job execution continues",
            job["job_id"],
        )
        return None


@router.post("/register", response_model=WorkerResponse)
def register(payload: WorkerRegister, conn=Depends(get_conn)):
    row = workers_repo.upsert_worker(
        conn,
        payload.worker_id,
        payload.platform,
        payload.architecture,
        payload.runtime,
        payload.agent_version,
        payload.max_concurrent_jobs,
        payload.available_memory_mb,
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
def heartbeat(
    worker_id: str,
    payload: WorkerHeartbeat,
    conn=Depends(get_conn),
):
    if workers_repo.touch_worker(
        conn,
        worker_id,
        payload.available_memory_mb,
        payload.available_vram_mb,
    ) is None:
        raise HTTPException(
            status_code=404,
            detail="unknown worker, register first",
        )

    conn.commit()


@router.post(
    "/{worker_id}/claim",
    response_model=JobResponse,
    responses={204: {"description": "no job available"}},
)
def claim(worker_id: str, conn=Depends(get_conn)):
    if workers_repo.touch_worker(conn, worker_id) is None:
        raise HTTPException(
            status_code=404,
            detail="unknown worker, register first",
        )

    job = workers_repo.claim_job_for_worker(conn, worker_id)
    conn.commit()

    if job is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    run_id = _ensure_mlflow_run(conn, job)

    if run_id:
        job = jobs_repo.get_job(conn, job["job_id"])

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


@router.post(
    "/{worker_id}/jobs/{job_id}/datasets",
    status_code=status.HTTP_204_NO_CONTENT,
)
def post_dataset(
    worker_id: str,
    job_id: int,
    payload: DatasetReport,
    conn=Depends(get_conn),
):
    job = _owned_job(conn, worker_id, job_id)

    if job["job_status"] != "RUNNING":
        raise HTTPException(
            status_code=409,
            detail="job is not running",
        )

    workers_repo.insert_job_dataset(
        conn,
        job_id,
        payload.model_dump(by_alias=True),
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


@router.get("", response_model=list[WorkerListItem])
def list_workers(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    conn=Depends(get_conn),
):
    return workers_repo.list_workers(conn, limit, offset)


@router.get("/{worker_id}", response_model=WorkerDetailResponse)
def get_worker(worker_id: str, conn=Depends(get_conn)):
    worker = workers_repo.get_worker(conn, worker_id)

    if worker is None:
        raise HTTPException(status_code=404, detail="worker not found")

    return worker


@router.get("/{worker_id}/jobs", response_model=list[JobResponse])
def get_worker_jobs(
    worker_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    conn=Depends(get_conn),
):
    worker = workers_repo.get_worker(conn, worker_id)

    if worker is None:
        raise HTTPException(status_code=404, detail="worker not found")

    return workers_repo.list_worker_jobs(
        conn, worker_id, limit, offset
    )


@router.get(
    "/{worker_id}/capacity",
    response_model=WorkerCapacityResponse,
)
def get_worker_capacity(
    worker_id: str,
    conn=Depends(get_conn),
):
    worker = workers_repo.get_worker_capacity(conn, worker_id)

    if worker is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="worker not found",
        )

    result = dict(worker)
    result["available_job_slots"] = max(
        result["max_concurrent_jobs"] - result["running_jobs"],
        0,
    )

    return result
