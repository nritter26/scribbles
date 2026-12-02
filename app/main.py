import asyncio
from contextlib import asynccontextmanager
from threading import Event

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI

from app.database import pool
from app.jobs.router import router as jobs_router
from app.kubernetes.reconciler import run_reconciliation_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True)

    stop_event = Event()

    reconciler_task = asyncio.create_task(
        asyncio.to_thread(
            run_reconciliation_loop,
            stop_event,
            pool,
        )
    )

    try:
        yield

    finally:
        stop_event.set()
        await reconciler_task
        pool.close()


app = FastAPI(lifespan=lifespan)

app.include_router(jobs_router)
