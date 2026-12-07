-- +goose Up

ALTER TABLE workers
ADD COLUMN max_concurrent_jobs INTEGER NOT NULL DEFAULT 1
CHECK (max_concurrent_jobs BETWEEN 1 AND 64);

-- +goose Down

ALTER TABLE workers
DROP COLUMN max_concurrent_jobs;
