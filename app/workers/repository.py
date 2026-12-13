from psycopg.types.json import Jsonb
from app.jobs import repository as jobs_repo


def touch_worker(
    conn,
    worker_id: str,
    available_memory_mb: int | None = None,
    available_vram_mb: int | None = None,
):
    return conn.execute(
        """
        UPDATE workers
        SET last_seen_at = NOW(),
            updated_at = NOW(),
            available_memory_mb = COALESCE(
                %s, available_memory_mb
            ),
            capabilities = CASE
                WHEN %s::INTEGER IS NOT NULL
                    AND capabilities ? 'gpu'
                THEN jsonb_set(
                    capabilities,
                    '{gpu,available_vram_mb}',
                    to_jsonb(%s::INTEGER),
                    true
                )
                ELSE capabilities
            END,
        resource_reported_at = CASE
            WHEN %s::INTEGER IS NOT NULL THEN NOW()
            ELSE resource_reported_at
        END
        WHERE worker_id = %s
        RETURNING worker_id
        """,
        (
            available_memory_mb,
            available_vram_mb,
            available_vram_mb,
            available_memory_mb,
            worker_id,
        ),
    ).fetchone()


def claim_job_for_worker(conn, worker_id: str):
    # Lock this worker before checking capacity and scheduling state
    # This serializes claims from the same worker
    worker = conn.execute(
        """
        SELECT max_concurrent_jobs
        FROM workers
        WHERE worker_id = %s
          AND last_seen_at >= NOW() - INTERVAL '60 seconds'
        FOR UPDATE
        """,
        (worker_id,),
    ).fetchone()

    if worker is None:
        return None

    claimed = conn.execute(
        """
        WITH next_job AS (
            SELECT j.job_id
            FROM jobs j
            JOIN workers w ON w.worker_id = %s

            -- Determine the worker's workload rotation position.
            CROSS JOIN LATERAL (
                SELECT
                    COUNT(*) AS type_count,
                    MAX(position) FILTER (
                        WHERE job_type = w.last_claimed_job_type
                    ) AS last_position
                FROM jsonb_array_elements_text(
                    COALESCE(
                        w.capabilities->'job_types',
                        '[]'::jsonb
                    )
                ) WITH ORDINALITY AS supported(job_type, position)
            ) rotation

            -- Find this job type's position in the worker's capabilities.
            LEFT JOIN LATERAL (
                SELECT position
                FROM jsonb_array_elements_text(
                    COALESCE(
                        w.capabilities->'job_types',
                        '[]'::jsonb
                    )
                ) WITH ORDINALITY AS supported(job_type, position)
                WHERE job_type = j.config->>'type'
                LIMIT 1
            ) workload_order ON TRUE

            WHERE j.job_status = 'QUEUED'
              AND j.execution_target = 'worker'
              AND (
                  j.retry_after IS NULL
                  OR j.retry_after <= NOW()
              )

              -- Enforce worker concurrency limit.
              AND (
                  SELECT COUNT(*)
                  FROM jobs active
                  WHERE active.worker_id = w.worker_id
                    AND active.job_status = 'RUNNING'
              ) < w.max_concurrent_jobs

              -- Worker must be online.
              AND w.last_seen_at >= NOW() - INTERVAL '60 seconds'

              -- Worker must have reported available memory recently.
              AND w.resource_reported_at >= NOW() - INTERVAL '60 seconds'

              -- Available RAM minus reservations made since
              -- the latest memory report must cover this job.
              AND (
                  w.available_memory_mb
                  - COALESCE(
                      (
                          SELECT SUM(
                              COALESCE(
                                  (active.requirements->>'min_memory_mb')::BIGINT,
                                  0
                              )
                          )
                          FROM jobs active
                          WHERE active.worker_id = w.worker_id
                            AND active.job_status = 'RUNNING'
                            AND active.assigned_at >= w.resource_reported_at
                      ),
                      0
                  )
              ) >= COALESCE(
                  (j.requirements->>'min_memory_mb')::BIGINT,
                  0
              )

              -- Enforce minimum available VRAM, accounting for
              -- reservations made by jobs assigned since the last report.
              AND (
                  COALESCE(
                      (j.requirements->>'min_vram_mb')::BIGINT,
                      0
                  ) = 0
                  OR (
                      CASE
                          WHEN w.capabilities #>> '{gpu,available_vram_mb}'
                               ~ '^[0-9]+$'
                          THEN (
                              w.capabilities #>> '{gpu,available_vram_mb}'
                          )::BIGINT
                          ELSE 0
                      END
                      - COALESCE(
                          (
                              SELECT SUM(
                                  COALESCE(
                                      (active.requirements->>'min_vram_mb')::BIGINT,
                                      0
                                  )
                              )
                              FROM jobs active
                              WHERE active.worker_id = w.worker_id
                                AND active.job_status = 'RUNNING'
                                AND active.assigned_at >= w.resource_reported_at
                          ),
                          0
                      )
                  ) >= COALESCE(
                      (j.requirements->>'min_vram_mb')::BIGINT,
                      0
                  )
              )

              -- Supported workload type.
              AND (
                  COALESCE(
                      w.capabilities->'job_types',
                      '[]'::jsonb
                  ) ? (j.config->>'type')
              )

              -- Accelerator matching.
              AND (
                  COALESCE(
                      j.requirements->>'accelerator',
                      'cpu'
                  ) = 'cpu'
                  OR (
                      j.requirements->>'accelerator' = 'cuda'
                      AND COALESCE(
                          w.capabilities->'accelerators',
                          '[]'::jsonb
                      ) ? 'cuda'
                  )
              )

              -- Platform restriction.
              AND (
                  j.requirements->'platforms' IS NULL
                  OR j.requirements->'platforms' = 'null'::jsonb
                  OR j.requirements->'platforms' ? w.platform
              )

              -- Architecture restriction.
              AND (
                  j.requirements->'architectures' IS NULL
                  OR j.requirements->'architectures' = 'null'::jsonb
                  OR j.requirements->'architectures' ? w.architecture
              )

              -- Minimum total system memory.
              AND (
                  CASE
                      WHEN w.capabilities->>'memory_mb' ~ '^[0-9]+$'
                      THEN (w.capabilities->>'memory_mb')::BIGINT
                      ELSE 0
                  END
              ) >= COALESCE(
                  (j.requirements->>'min_memory_mb')::BIGINT,
                  0
              )

            -- First claim: preserve global FIFO.
            -- Subsequent claims: rotate through eligible workload types.
            ORDER BY
                CASE
                    WHEN rotation.last_position IS NULL
                    THEN j.created_at
                END,
                CASE
                    WHEN rotation.last_position IS NOT NULL THEN
                        CASE
                            WHEN workload_order.position > rotation.last_position
                            THEN workload_order.position - rotation.last_position
                            ELSE rotation.type_count
                                 + workload_order.position
                                 - rotation.last_position
                        END
                END,
                j.created_at,
                j.job_id

            LIMIT 1
            FOR UPDATE OF j SKIP LOCKED
        )
        UPDATE jobs
        SET job_status = 'RUNNING',
            worker_id = %s,
            assigned_at = NOW(),
            started_at = NOW(),
            attempt = attempt + 1,
            retry_after = NULL,
            updated_at = NOW()
        FROM next_job
        WHERE jobs.job_id = next_job.job_id
        RETURNING jobs.*
        """,
        (worker_id, worker_id),
    ).fetchone()

    # Advance the rotation cursor only after successfully claiming a job
    if claimed is not None:
        conn.execute(
            """
            UPDATE workers
            SET last_claimed_job_type = %s
            WHERE worker_id = %s
            """,
            (claimed["config"]["type"], worker_id),
        )

    return claimed


def requeue_jobs_of_lost_workers(conn, stale_seconds: int = 60):
    lost = conn.execute(
        """
        SELECT j.job_id, j.worker_id
        FROM jobs j
        JOIN workers w ON w.worker_id = j.worker_id
        WHERE j.job_status = 'RUNNING'
          AND w.last_seen_at < NOW() - make_interval(secs => %s)
        FOR UPDATE OF j SKIP LOCKED
        """,
        (stale_seconds,),
    ).fetchall()

    updated = []
    for row in lost:
        job = jobs_repo.requeue_or_fail_job(
            conn, row["job_id"], f"worker lost: {row['worker_id']}"
        )
        if job is not None:
            updated.append(job)
    return updated


def list_workers(conn, limit: int = 100, offset: int = 0):
    return conn.execute(
        """
        SELECT *,
            CASE
                WHEN last_seen_at >= NOW() - INTERVAL '60 seconds'
                THEN 'ONLINE'
                ELSE 'OFFLINE'
            END AS status
        FROM workers
        ORDER BY last_seen_at DESC, worker_id
        LIMIT %s OFFSET %s
        """,
        (limit, offset),
    ).fetchall()


def get_worker(conn, worker_id: str):
    return conn.execute(
        """
        SELECT *,
            CASE
                WHEN last_seen_at >= NOW() - INTERVAL '60 seconds'
                THEN 'ONLINE'
                ELSE 'OFFLINE'
            END AS status
        FROM workers
        WHERE worker_id = %s
        """,
        (worker_id,),
    ).fetchone()


def get_worker_capacity(conn, worker_id: str):
    return conn.execute(
        """
        WITH running AS (
            SELECT
                worker_id,
                COUNT(*) AS running_jobs,
                COALESCE(
                    SUM(
                        CASE
                            WHEN assigned_at >= (
                                SELECT resource_reported_at
                                FROM workers
                                WHERE workers.worker_id = jobs.worker_id
                            )
                            THEN COALESCE(
                                (requirements->>'min_memory_mb')::BIGINT,
                                0
                            )
                            ELSE 0
                        END
                    ),
                    0
                ) AS reserved_memory_mb,
                COALESCE(
                    SUM(
                        CASE
                            WHEN assigned_at >= (
                                SELECT resource_reported_at
                                FROM workers
                                WHERE workers.worker_id = jobs.worker_id
                            )
                            THEN COALESCE(
                                (requirements->>'min_vram_mb')::BIGINT,
                                0
                            )
                            ELSE 0
                        END
                    ),
                    0
                ) AS reserved_vram_mb
            FROM jobs
            WHERE job_status = 'RUNNING'
            GROUP BY worker_id
        )
        SELECT
            w.worker_id,
            w.platform,
            w.architecture,
            w.runtime,

            w.max_concurrent_jobs,
            COALESCE(r.running_jobs, 0) AS running_jobs,

            w.capabilities->'job_types' AS supported_job_types,
            w.capabilities->'accelerators' AS accelerators,

            NULLIF(w.capabilities->>'memory_mb', '')::BIGINT
                AS total_memory_mb,
            w.available_memory_mb AS reported_available_memory_mb,
            COALESCE(r.reserved_memory_mb, 0) AS reserved_memory_mb,

            CASE
                WHEN w.resource_reported_at IS NULL THEN NULL
                ELSE GREATEST(
                    w.available_memory_mb
                    - COALESCE(r.reserved_memory_mb, 0),
                    0
                )
            END AS schedulable_memory_mb,

            CASE
                WHEN w.capabilities #>> '{gpu,available_vram_mb}'
                     ~ '^[0-9]+$'
                THEN (
                    w.capabilities #>> '{gpu,available_vram_mb}'
                )::BIGINT
                ELSE NULL
            END AS reported_available_vram_mb,

            COALESCE(r.reserved_vram_mb, 0) AS reserved_vram_mb,

            CASE
                WHEN w.capabilities #>> '{gpu,available_vram_mb}'
                     ~ '^[0-9]+$'
                THEN GREATEST(
                    (
                        w.capabilities #>> '{gpu,available_vram_mb}'
                    )::BIGINT
                    - COALESCE(r.reserved_vram_mb, 0),
                    0
                )
                ELSE NULL
            END AS schedulable_vram_mb,

            w.last_seen_at,
            w.resource_reported_at,

            CASE
                WHEN w.last_seen_at >= NOW() - INTERVAL '60 seconds'
                THEN 'ONLINE'
                ELSE 'OFFLINE'
            END AS status

        FROM workers w
        LEFT JOIN running r ON r.worker_id = w.worker_id
        WHERE w.worker_id = %s
        """,
        (worker_id,),
    ).fetchone()


def list_worker_jobs(conn, worker_id: str, limit: int = 50, offset: int = 0):
    return conn.execute(
        """
        SELECT *
        FROM jobs
        WHERE worker_id = %s
        ORDER BY created_at DESC, job_id DESC
        LIMIT %s OFFSET %s
        """,
        (worker_id, limit, offset),
    ).fetchall()


def insert_metrics(conn, job_id: int, points: list[tuple[str, int, float]]):
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO metrics (job_id, key, step, value)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (job_id, key, step) DO NOTHING
            """,
            [(job_id, key, step, value) for key, step, value in points],
        )


def requeue_orphaned_jobs_of_worker(conn, worker_id: str):
    rows = conn.execute(
        """
        SELECT job_id
        FROM jobs
        WHERE worker_id = %s
          AND job_status = 'RUNNING'
        FOR UPDATE SKIP LOCKED
        """,
        (worker_id,),
    ).fetchall()

    updated = []
    for row in rows:
        job = jobs_repo.requeue_or_fail_job(
            conn, row["job_id"], f"worker restarted: {worker_id}"
        )
        if job is not None:
            updated.append(job)
    return updated


def upsert_worker(
    conn,
    worker_id: str,
    platform: str,
    architecture: str,
    runtime: str,
    agent_version: str | None,
    max_concurrent_jobs: int,
    available_memory_mb: int,
    capabilities: dict,
    metadata: dict,
):
    return conn.execute(
        """
        INSERT INTO workers (
            worker_id, platform, architecture, runtime,
            agent_version, max_concurrent_jobs,
            available_memory_mb, resource_reported_at,
            capabilities, metadata
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), %s, %s)
        ON CONFLICT (worker_id) DO UPDATE
        SET platform = EXCLUDED.platform,
            architecture = EXCLUDED.architecture,
            runtime = EXCLUDED.runtime,
            agent_version = EXCLUDED.agent_version,
            max_concurrent_jobs = EXCLUDED.max_concurrent_jobs,
            available_memory_mb = EXCLUDED.available_memory_mb,
            resource_reported_at = NOW(),
            capabilities = EXCLUDED.capabilities,
            metadata = EXCLUDED.metadata,
            last_seen_at = NOW(),
            updated_at = NOW()
        RETURNING *
        """,
        (
            worker_id,
            platform,
            architecture,
            runtime,
            agent_version,
            max_concurrent_jobs,
            available_memory_mb,
            Jsonb(capabilities),
            Jsonb(metadata),
        ),
    ).fetchone()


def mark_metrics_mlflow_synced(conn, metric_ids: list[int]):
    if not metric_ids:
        return

    conn.execute(
        """
        UPDATE metrics
        SET mlflow_synced_at = NOW()
        WHERE metric_id = ANY(%s)
          AND mlflow_synced_at IS NULL
        """,
        (metric_ids,),
    )


def list_pending_mlflow_metrics(conn, limit: int = 500):
    return conn.execute(
        """
        SELECT
            m.metric_id,
            m.key,
            m.step,
            m.value,
            (EXTRACT(EPOCH FROM m.ts) * 1000)::BIGINT AS timestamp,
            j.mlflow_run_id
        FROM metrics m
        JOIN jobs j ON j.job_id = m.job_id
        WHERE m.mlflow_synced_at IS NULL
          AND j.mlflow_run_id IS NOT NULL
        ORDER BY m.metric_id
        LIMIT %s
        """,
        (limit,),
    ).fetchall()


def insert_job_dataset(conn, job_id: int, dataset: dict):
    row = conn.execute(
        """
        INSERT INTO job_datasets (
            job_id,
            name,
            digest,
            source_type,
            source,
            dataset_schema,
            dataset_profile,
            context,
            files
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (job_id, name, digest, context)
        DO NOTHING
        RETURNING dataset_id
        """,
        (
            job_id,
            dataset["name"],
            dataset["digest"],
            dataset["source_type"],
            dataset["source"],
            dataset.get("schema"),
            dataset.get("profile"),
            dataset["context"],
            Jsonb(dataset["files"]),
        ),
    ).fetchone()

    if row is not None:
        return row

    return conn.execute(
        """
        SELECT dataset_id
        FROM job_datasets
        WHERE job_id = %s
          AND name = %s
          AND digest = %s
          AND context = %s
        """,
        (
            job_id,
            dataset["name"],
            dataset["digest"],
            dataset["context"],
        ),
    ).fetchone()


def list_pending_mlflow_datasets(conn, limit: int = 100):
    return conn.execute(
        """
        SELECT
            d.dataset_id,
            d.name,
            d.digest,
            d.source_type,
            d.source,
            d.dataset_schema,
            d.dataset_profile,
            d.context,
            j.mlflow_run_id
        FROM job_datasets d
        JOIN jobs j ON j.job_id = d.job_id
        WHERE d.mlflow_synced_at IS NULL
          AND j.mlflow_run_id IS NOT NULL
        ORDER BY d.dataset_id
        LIMIT %s
        """,
        (limit,),
    ).fetchall()


def mark_job_datasets_mlflow_synced(
    conn,
    dataset_ids: list[int],
):
    if not dataset_ids:
        return

    conn.execute(
        """
        UPDATE job_datasets
        SET mlflow_synced_at = NOW()
        WHERE dataset_id = ANY(%s)
          AND mlflow_synced_at IS NULL
        """,
        (dataset_ids,),
    )


def create_job_artifact(
    conn,
    *,
    job_id: int,
    attempt: int,
    worker_id: str,
    name: str,
    artifact_type: str,
    bucket: str,
    object_key: str,
    content_type: str,
    size_bytes: int,
    sha256: str,
):
    return conn.execute(
        """
        INSERT INTO job_artifacts (
            job_id,
            attempt,
            worker_id,
            name,
            artifact_type,
            bucket,
            object_key,
            content_type,
            size_bytes,
            sha256,
            upload_status
        )
        VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, 'PENDING'
        )
        ON CONFLICT (bucket, object_key)
        DO UPDATE SET
            worker_id = EXCLUDED.worker_id,
            content_type = EXCLUDED.content_type,
            size_bytes = EXCLUDED.size_bytes,
            sha256 = EXCLUDED.sha256,
            upload_status = 'PENDING',
            uploaded_at = NULL,
            mlflow_synced_at = NULL
        RETURNING *
        """,
        (
            job_id,
            attempt,
            worker_id,
            name,
            artifact_type,
            bucket,
            object_key,
            content_type,
            size_bytes,
            sha256,
        ),
    ).fetchone()


def get_job_artifact(
    conn,
    artifact_id: int,
    job_id: int,
    worker_id: str,
):
    return conn.execute(
        """
        SELECT *
        FROM job_artifacts
        WHERE artifact_id = %s
          AND job_id = %s
          AND worker_id = %s
        """,
        (artifact_id, job_id, worker_id),
    ).fetchone()


def mark_job_artifact_uploaded(
    conn,
    artifact_id: int,
    job_id: int,
    worker_id: str,
):
    return conn.execute(
        """
        UPDATE job_artifacts
        SET upload_status = 'UPLOADED',
            uploaded_at = NOW()
        WHERE artifact_id = %s
          AND job_id = %s
          AND worker_id = %s
          AND upload_status IN ('PENDING', 'UPLOADED')
        RETURNING *
        """,
        (artifact_id, job_id, worker_id),
    ).fetchone()


def mark_job_artifact_failed(
    conn,
    artifact_id: int,
    job_id: int,
    worker_id: str,
):
    return conn.execute(
        """
        UPDATE job_artifacts
        SET upload_status = 'FAILED'
        WHERE artifact_id = %s
          AND job_id = %s
          AND worker_id = %s
          AND upload_status = 'PENDING'
        RETURNING *
        """,
        (artifact_id, job_id, worker_id),
    ).fetchone()
