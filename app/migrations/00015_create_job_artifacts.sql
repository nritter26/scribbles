-- +goose Up

CREATE TABLE job_artifacts (
    artifact_id BIGSERIAL PRIMARY KEY,

    job_id INTEGER NOT NULL
        REFERENCES jobs(job_id) ON DELETE CASCADE,

    attempt INTEGER NOT NULL CHECK (attempt >= 0),

    worker_id TEXT
        REFERENCES workers(worker_id) ON DELETE SET NULL,

    name TEXT NOT NULL,
    artifact_type TEXT NOT NULL,

    bucket TEXT NOT NULL,
    object_key TEXT NOT NULL,

    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    size_bytes BIGINT CHECK (size_bytes IS NULL OR size_bytes >= 0),
    sha256 TEXT,

    upload_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (upload_status IN ('PENDING', 'UPLOADED', 'FAILED')),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    uploaded_at TIMESTAMPTZ,
    mlflow_synced_at TIMESTAMPTZ,

    CONSTRAINT job_artifacts_bucket_object_key_unique
        UNIQUE (bucket, object_key)
);

CREATE INDEX idx_job_artifacts_job_attempt
    ON job_artifacts(job_id, attempt);

CREATE INDEX idx_job_artifacts_worker
    ON job_artifacts(worker_id);

CREATE INDEX idx_job_artifacts_upload_status
    ON job_artifacts(upload_status)
    WHERE upload_status <> 'UPLOADED';


-- +goose Down

DROP TABLE IF EXISTS job_artifacts;
