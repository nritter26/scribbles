-- +goose Up

UPDATE jobs
SET updated_at = created_at
WHERE updated_at IS NULL;

ALTER TABLE jobs
ALTER COLUMN updated_at SET DEFAULT NOW();

ALTER TABLE jobs
ALTER COLUMN updated_at SET NOT NULL;


-- +goose Down

ALTER TABLE jobs
ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE jobs
ALTER COLUMN updated_at DROP DEFAULT;
