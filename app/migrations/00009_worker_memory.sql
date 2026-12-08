-- +gooseUp

ALTER TABLE workers
ADD COLUMN available_memory_mb INTEGER NOT NULL DEFAULT 0
CHECK (available_memory_mb >= 0);

ALTER TABLE workers
ADD COLUMN resource_reported_at TIMESTAMPTZ;

-- +gooseDown

ALTER TABLE workers
DROP COLUMN resource_reported_at;

ALTER TABLE workers
DROP COLUMN available_memory_mb;
