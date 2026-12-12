-- +goose Up

ALTER TABLE jobs
ADD COLUMN mlflow_params_synced_at TIMESTAMPTZ;

CREATE INDEX jobs_mlflow_params_pending_idx
ON jobs (updated_at)
WHERE mlflow_run_id IS NOT NULL
  AND mlflow_params_synced_at IS NULL;

-- +goose Down

DROP INDEX jobs_mlflow_params_pending_idx;

ALTER TABLE jobs
DROP COLUMN mlflow_params_synced_at;
