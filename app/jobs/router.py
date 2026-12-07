from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.database import get_conn
from app.jobs import repository
from app.jobs.schemas import JobCreate, JobResponse, JobStatus, MetricResponse
from app.jobs import service

class ErrorMessage(BaseModel):
    detail: str


router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    responses={404: {"model": ErrorMessage, "description": "job not found"}},
)


@router.get("", response_model=list[JobResponse])
def list_jobs(
    job_status: JobStatus | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    return repository.list_jobs(
        conn,
        status=job_status.value if job_status else None,
        limit=limit,
        offset=offset,
    )


@router.get("/{job_id}",
            response_model=JobResponse,
)
def get_job(job_id: int, conn=Depends(get_conn)):
    row = repository.get_job(conn, job_id)
    if row is None:
        raise HTTPException(status_code=404, detail="job not found")
    return row


@router.post(
    "",
    response_model=JobResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_job(payload: JobCreate, conn=Depends(get_conn)):
    try:
        return service.submit_job(
            conn,
            payload.config.model_dump(),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=442,
            detail=str(exc),
        )

    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        )


@router.get("/{job_id}/metrics",
            response_model=list[MetricResponse],
)
def get_job_metrics(
    job_id: int,
    key: str | None = None,
    after_id: int | None = Query(None, ge=0),
    limit: int = Query(1000, ge=1, le=5000),
    conn=Depends(get_conn),
):
    if repository.get_job(conn, job_id) is None:
        raise HTTPException(status_code=404, detail="job not found")
    return repository.list_metrics(
        conn, job_id, key=key, after_id=after_id, limit=limit
    )
