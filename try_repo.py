import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from app.jobs.repository import create_job, get_job, list_jobs, claim_next_job, finish_job, fail_stale_running

load_dotenv()

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    job = create_job(conn, {"type": "fake", "steps": 5})
    print("created:", job)

    print("fetched:", get_job(conn, job["job_id"]))
    print("missing:", get_job(conn, 999999))

    print("queued count:", len(list_jobs(conn, status="QUEUED")))
    print("all count:", len(list_jobs(conn)))

    conn.rollback()  # undo the test insert so the table stays clean

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    job = create_job(conn, {"type": "fake", "steps": 5})
    claimed = claim_next_job(conn)
    print("claimed:", claimed and claimed["job_status"])        # RUNNING
    print("claim again:", claim_next_job(conn))                 # None
    print("finish:", finish_job(conn, job["job_id"], "SUCCEEDED") and "ok")   # ok
    print("finish again:", finish_job(conn, job["job_id"], "SUCCEEDED"))      # None

    job2 = create_job(conn, {"type": "fake", "steps": 5})
    claim_next_job(conn)
    print("stale fixed:", fail_stale_running(conn))             # 1

    conn.rollback()  # undo the test insert so the table stays clean
