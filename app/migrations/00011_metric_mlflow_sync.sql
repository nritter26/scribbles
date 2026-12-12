-- +goose Up

ALTER TABLE metrics
ADD COLUMN mlflow_synced_at TIMESTAMPTZ;

CREATE INDEX metrics_mlflow_pending_idx
ON metrics (metric_id)
WHERE mlflow_synced_at IS NULL;


-- +goose Down

DROP INDEX metrics_mlflow_pending_idx;

ALTER TABLE metrics
DROP COLUMN mlflow_synced_at;
