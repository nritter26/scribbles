-- +goose Up

CREATE TABLE job_datasets (
    dataset_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,

    name TEXT NOT NULL,
    digest TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source TEXT NOT NULL,

    dataset_schema TEXT,
    dataset_profile TEXT,

    context TEXT NOT NULL
        CHECK (context IN ('training', 'evaluation')),

    files JSONB NOT NULL DEFAULT '[]'::jsonb,

    mlflow_synced_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT job_datasets_identity_uniq
        UNIQUE (job_id, name, digest, context),

    CONSTRAINT job_datasets_digest_check
        CHECK (digest ~ '^[0-9a-f]{64}$')
);

CREATE INDEX job_datasets_mlflow_pending_idx
ON job_datasets (dataset_id)
WHERE mlflow_synced_at IS NULL;


-- +goose Down

DROP TABLE job_datasets;
