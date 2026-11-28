-- +goose Up
CREATE TABLE metrics (
    metric_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id    INT              NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    key       TEXT             NOT NULL,
    step      INT              NOT NULL,
    ts        TIMESTAMPTZ      NOT NULL DEFAULT now(),
    value     DOUBLE PRECISION NOT NULL,
    CONSTRAINT metrics_job_key_step_uniq UNIQUE (job_id, key, step)
);

-- +goose Down
DROP TABLE metrics;
