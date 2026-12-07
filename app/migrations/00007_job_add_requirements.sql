-- +goose Up

ALTER TABLE jobs
ADD COLUMN requirements JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE jobs
ADD COLUMN execution_target TEXT NOT NULL DEFAULT 'worker';

ALTER TABLE jobs
ADD CONSTRAINT jobs_execution_target_check
CHECK (execution_target IN ('worker', 'kubernetes'));

UPDATE jobs
SET execution_target = 'kubernetes'
WHERE config->>'type' = 'gpu_demo';


-- +goose Down

ALTER TABLE jobs DROP COLUMN requirements;
ALTER TABLE jobs DROP CONSTRAINT jobs_execution_target_check;
ALTER TABLE jobs DROP COLUMN execution_target;
