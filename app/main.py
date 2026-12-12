import asyncio
import os
from contextlib import asynccontextmanager
from threading import Event

from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()

from app.database import pool
from app.jobs.router import router as jobs_router
from app.kubernetes.controller import run_job_controller_loop
from app.workers.reaper import run_reaper_loop
from app.workers.router import router as workers_router
from app.integrations.mlflow_sync import run_mlflow_sync_loop

@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True)
    stop_event = Event()

    tasks = [
        asyncio.create_task(
            asyncio.to_thread(run_reaper_loop, stop_event, pool)
        ),
        asyncio.create_task(
            asyncio.to_thread(run_mlflow_sync_loop, stop_event, pool)
        ),
    ]

    if os.environ.get("ENABLE_K8S_CONTROLLER", "1") == "1":
        tasks.append(
            asyncio.create_task(
                asyncio.to_thread(run_job_controller_loop, stop_event, pool)
            )
        )

    try:
        yield
    finally:
        stop_event.set()
        await asyncio.gather(*tasks)
        pool.close()


app = FastAPI(lifespan=lifespan)

app.include_router(jobs_router)
app.include_router(workers_router)
