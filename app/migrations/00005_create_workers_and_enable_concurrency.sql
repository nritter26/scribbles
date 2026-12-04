-- +goose Up

-- worker registry
CREATE TABLE workers (
    worker_id       TEXT PRIMARY KEY,
    platform        TEXT NOT NULL,
    architecture    TEXT NOT NULL,
    runtime         TEXT NOT NULL,

    agent_version   TEXT,

    capabilities    JSONB NOT NULL DEFAULT '{}'::jsonb,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- worker heartbeat lookup
CREATE INDEX workers_last_seen_idx
ON workers (last_seen_at);

--  associate jobs with their assigned workers
-- nullable because newly submitted jobs aren't assigned yet
ALTER TABLE jobs
ADD COLUMN worker_id TEXT REFERENCES workers(worker_id) ON DELETE SET NULL;

ALTER TABLE jobs
ADD COLUMN assigned_at TIMESTAMPTZ;

CREATE INDEX jobs_worker_status_idx
ON jobs (worker_id, job_status, created_at)
WHERE worker_id IS NOT NULL;

-- remove the global single-active-job restricsion
DROP INDEX IF EXISTS one_running_job;
DROP INDEX IF EXISTS one_active_gpu_job;


-- +goose Down

-- WARNING: this rollback requires no more than one active job
CREATE UNIQUE INDEX one_active_gpu_job
ON jobs ((true))
WHERE job_status IN ('SUBMITTING', 'RUNNING');

DROP INDEX IF EXISTS jobs_worker_status_idx;

ALTER TABLE jobs DROP COLUMN IF EXISTS assigned_at;
ALTER TABLE jobs DROP COLUMN IF EXISTS worker_id;

DROP INDEX IF EXISTS workers_last_seen_idx;
DROP TABLE IF EXISTS workers;
