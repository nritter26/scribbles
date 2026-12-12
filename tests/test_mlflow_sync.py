from contextlib import contextmanager
from unittest.mock import MagicMock

from app.integrations.mlflow_sync import sync_once


class FakePool:
    @contextmanager
    def connection(self):
        yield MagicMock()


class FakeMLflowClient:
    enabled = True

    def __init__(self, fail_inputs=False):
        self.fail_inputs = fail_inputs
        self.input_calls = []
        self.updated_runs = []

    def log_batch(self, *args, **kwargs):
        pass

    def log_inputs(self, run_id, datasets):
        self.input_calls.append((run_id, datasets))

        if self.fail_inputs:
            raise RuntimeError("MLflow unavailable")

    def update_run(self, run_id, status):
        self.updated_runs.append((run_id, status))


def dataset(dataset_id, context, run_id="run-123"):
    return {
        "dataset_id": dataset_id,
        "name": "mnist",
        "digest": f"{dataset_id:064x}",
        "source_type": "http",
        "source": "https://example.com/mnist.gz",
        "dataset_schema": '{"features": [784]}',
        "dataset_profile": '{"num_examples": 60000}',
        "context": context,
        "mlflow_run_id": run_id,
    }


def test_sync_once_logs_and_acknowledges_datasets(monkeypatch):
    training = dataset(1, "training")
    evaluation = dataset(2, "evaluation")

    monkeypatch.setattr(
        "app.integrations.mlflow_sync.jobs_repo.list_pending_mlflow_params",
        lambda conn: [],
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.list_pending_mlflow_metrics",
        lambda conn: [],
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.list_pending_mlflow_datasets",
        lambda conn: [training, evaluation],
    )

    acknowledged = []

    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.mark_job_datasets_mlflow_synced",
        lambda conn, ids: acknowledged.extend(ids),
    )

    monkeypatch.setattr(
        "app.integrations.mlflow_sync.jobs_repo.list_pending_mlflow_status_jobs",
        lambda conn: [],
    )

    client = FakeMLflowClient()

    sync_once(FakePool(), client)

    assert len(client.input_calls) == 1

    run_id, datasets = client.input_calls[0]

    assert run_id == "run-123"
    assert len(datasets) == 2
    assert {item["context"] for item in datasets} == {
        "training",
        "evaluation",
    }

    assert acknowledged == [1, 2]


def test_sync_once_does_not_acknowledge_failed_datasets(monkeypatch):
    pending = dataset(1, "training")

    monkeypatch.setattr(
        "app.integrations.mlflow_sync.jobs_repo.list_pending_mlflow_params",
        lambda conn: [],
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.list_pending_mlflow_metrics",
        lambda conn: [],
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.list_pending_mlflow_datasets",
        lambda conn: [pending],
    )

    acknowledged = []

    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.mark_job_datasets_mlflow_synced",
        lambda conn, ids: acknowledged.extend(ids),
    )

    monkeypatch.setattr(
        "app.integrations.mlflow_sync.jobs_repo.list_pending_mlflow_status_jobs",
        lambda conn: [],
    )

    client = FakeMLflowClient(fail_inputs=True)

    sync_once(FakePool(), client)

    assert len(client.input_calls) == 1
    assert acknowledged == []


def test_sync_once_skips_mlflow_when_disabled():
    client = FakeMLflowClient()
    client.enabled = False

    sync_once(FakePool(), client)

    assert client.input_calls == []


def test_sync_once_retries_failed_datasets(monkeypatch):
    pending = dataset(1, "training")
    acknowledged = []

    monkeypatch.setattr(
        "app.integrations.mlflow_sync.jobs_repo.list_pending_mlflow_params",
        lambda conn: [],
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.list_pending_mlflow_metrics",
        lambda conn: [],
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.list_pending_mlflow_datasets",
        lambda conn: [pending],
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.workers_repo.mark_job_datasets_mlflow_synced",
        lambda conn, ids: acknowledged.extend(ids),
    )
    monkeypatch.setattr(
        "app.integrations.mlflow_sync.jobs_repo.list_pending_mlflow_status_jobs",
        lambda conn: [],
    )

    client = FakeMLflowClient(fail_inputs=True)
    pool = FakePool()

    # first attempt fails
    sync_once(pool, client)

    assert acknowledged == []

    # MLflow becomes available
    client.fail_inputs = False

    # second attempt succeeds
    sync_once(pool, client)

    assert len(client.input_calls) == 2
    assert acknowledged == [1]
