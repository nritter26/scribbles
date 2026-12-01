-- +goose Up
CREATE TYPE job_status AS ENUM ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED', 'SUBMITTING');

CREATE TABLE jobs (
    job_id        INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_status    job_status  NOT NULL DEFAULT 'QUEUED',
    config        jsonb       NOT NULL,
    error         text,
    mlflow_run_id text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    started_at    timestamptz,
    finished_at   timestamptz
);

-- only one job may be RUNNING at a time (single GPU)
CREATE UNIQUE INDEX one_running_job ON jobs ((true)) WHERE job_status = 'RUNNING';

-- fast "oldest queued job" lookup for the worker
CREATE INDEX jobs_queued_idx ON jobs (created_at) WHERE job_status = 'QUEUED';

-- +goose Down
DROP INDEX jobs_queued_idx;
DROP INDEX one_running_job;
DROP TABLE jobs;
DROP TYPE job_status;
