-- +goose Up
ALTER TABLE workers
ADD COLUMN last_claimed_job_type TEXT;

-- +goose Down
ALTER TABLE workers
DROP COLUMN last_claimed_job_type;
