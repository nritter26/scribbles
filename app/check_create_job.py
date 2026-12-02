import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from app.jobs import repository
from app.kubernetes.jobs import create_gpu_job


def main():
    load_dotenv(Path(".env"))

    config = {
        "type": "gpu_demo",
        "epochs": 2,
        "batch_size": 128,
        "steps_per_epoch": 50,
    }

    with psycopg.connect(
        os.environ["DATABASE_URL"],
        row_factory=dict_row,
    ) as conn:
        # 1. Create the database record.
        db_job = repository.create_job(conn, config)
        job_id = db_job["job_id"]
        print(f"Created database job: {job_id}")

        # 2. Mark it as submitting.

        conn.execute(
            """
            UPDATE jobs
            SET job_status = 'SUBMITTING',
                updated_at = NOW()
            WHERE job_id = %s
            """,
            (job_id,),
        )

        conn.commit()

        try:
            # 3. Submit the same job ID to Kubernetes
            k8s_job = create_gpu_job(
                job_id=job_id,
                config=config,
            )
            print(f"Created Kubernetes Job: {k8s_job.metadata.name}")

        except Exception as exc:
            repository.mark_job_failed(conn, job_id, str(exc))
            conn.commit()
            raise

    print(f"Job {job_id} submitted successfully.")


if __name__ == "__main__":
    main()
