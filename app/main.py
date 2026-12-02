from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.types import Lifespan

from app.database import pool
from app.jobs.router import router as jobs_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True)
    yield
    pool.close()

app = FastAPI(lifespan=lifespan)
app.include_router(jobs_router)
