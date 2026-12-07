-- +goose Up
ALTER TABLE jobs
    ADD COLUMN attempt INT NOT NULL DEFAULT 0,
    ADD COLUMN max_attempts INT NOT NULL DEFAULT 3,
    ADD COLUMN retry_after TIMESTAMPTZ;

CREATE INDEX jobs_queue_idx
ON jobs (created_at, job_id)
WHERE job_status = 'QUEUED';

-- +goose Down
DROP INDEX IF EXISTS jobs_queue_idx;
ALTER TABLE jobs
    DROP COLUMN retry_after,
    DROP COLUMN max_ateempts,
    DROP COLUMN attempt;
