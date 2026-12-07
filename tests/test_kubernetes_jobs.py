from unittest.mock import MagicMock

import pytest
from kubernetes.client.rest import ApiException

from app.kubernetes import jobs


CONFIG = {
    "type": "gpu_demo",
    "epochs": 2,
    "batch_size": 32,
    "steps_per_epoch": 10,
}


def test_create_gpu_job_success(monkeypatch):
    api = MagicMock()
    created = MagicMock()
    api.create_namespaced_job.return_value = created

    monkeypatch.setattr(jobs, "get_batch_api", lambda: api)

    result = jobs.create_gpu_job(123, CONFIG, 1)

    assert result is created
    api.create_namespaced_job.assert_called_once()


def test_create_gpu_job_conflict_reads_existing(monkeypatch):
    api = MagicMock()
    existing = MagicMock()

    api.create_namespaced_job.side_effect = ApiException(status=409)
    api.read_namespaced_job.return_value = existing

    monkeypatch.setattr(jobs, "get_batch_api", lambda: api)

    result = jobs.create_gpu_job(123, CONFIG, 1)

    assert result is existing
    api.read_namespaced_job.assert_called_once_with(
        name="mallard-job-123-a1",
        namespace=jobs.NAMESPACE,
    )


def test_create_gpu_job_timeout_but_job_exists(monkeypatch):
    api = MagicMock()
    existing = MagicMock()

    api.create_namespaced_job.side_effect = TimeoutError("Request timed out")
    api.read_namespaced_job.return_value = existing

    monkeypatch.setattr(jobs, "get_batch_api", lambda: api)

    result = jobs.create_gpu_job(123, CONFIG, 1)

    assert result is existing


def test_create_gpu_job_timeout_and_job_missing(monkeypatch):
    api = MagicMock()

    api.create_namespaced_job.side_effect = TimeoutError("Request timed out")
    api.read_namespaced_job.side_effect = ApiException(status=404)

    monkeypatch.setattr(jobs, "get_batch_api", lambda: api)

    with pytest.raises(jobs.KubernetesSubmissionUnknown):
        jobs.create_gpu_job(123, CONFIG, 1)


def test_create_gpu_job_server_error_but_job_exists(monkeypatch):
    api = MagicMock()
    existing = MagicMock()

    api.create_namespaced_job.side_effect = ApiException(status=500)
    api.read_namespaced_job.return_value = existing

    monkeypatch.setattr(jobs, "get_batch_api", lambda: api)

    result = jobs.create_gpu_job(123, CONFIG, 1)

    assert result is existing


def test_create_gpu_job_verification_fails(monkeypatch):
    api = MagicMock()

    api.create_namespaced_job.side_effect = TimeoutError("Request timed out")
    api.read_namespaced_job.side_effect = ApiException(status=503)

    monkeypatch.setattr(jobs, "get_batch_api", lambda: api)

    with pytest.raises(jobs.KubernetesSubmissionUnknown):
        jobs.create_gpu_job(123, CONFIG, 1)
