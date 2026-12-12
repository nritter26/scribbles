-- +goose Up

ALTER TABLE jobs
ADD COLUMN mlflow_status_synced_at TIMESTAMPTZ;


-- +goose Down

ALTER TABLE jobs
DROP COLUMN mlflow_status_synced_at;
