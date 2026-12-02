-- +goose Up
CREATE TYPE job_status AS ENUM (
    'QUEUED',
    'SUBMITTING',
    'RUNNING',
    'SUCCEEDED',
    'FAILED',
    'CANCELLED'
);

CREATE TABLE jobs (
    job_id        INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_status    job_status NOT NULL DEFAULT 'QUEUED',
    config        jsonb NOT NULL,
    error         text,
    mlflow_run_id text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    started_at    timestamptz,
    updated_at    timestamptz,
    finished_at   timestamptz
);

-- Allow only one active job at a time
CREATE UNIQUE INDEX one_active_gpu_job
ON jobs ((true))
WHERE job_status IN ('SUBMITTING', 'RUNNING');

-- Fast oldest queued job lookup
CREATE INDEX jobs_queued_idx
ON jobs (created_at)
WHERE job_status = 'QUEUED';

-- +goose Down
DROP INDEX jobs_queued_idx;
DROP INDEX one_active_gpu_job;
DROP TABLE jobs;
DROP TYPE job_status;
