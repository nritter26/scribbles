-- +goose Up

ALTER TABLE jobs
ADD COLUMN IF NOT EXISTS updated_at timestamptz;

DROP INDEX IF EXISTS one_running_job;

CREATE UNIQUE INDEX IF NOT EXISTS one_active_gpu_job
ON jobs ((true))
WHERE job_status IN ('SUBMITTING', 'RUNNING');

-- +goose Down

DROP INDEX IF EXISTS one_active_gpu_job;

CREATE UNIQUE INDEX IF NOT EXISTS one_running_job
ON jobs ((true))
WHERE job_status IN ('SUBMITTING', 'RUNNING');

ALTER TABLE jobs
DROP COLUMN IF EXISTS updated_at;
