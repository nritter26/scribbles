import hashlib

from app.jobs import repository as jobs_repo

import os
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://test:test@localhost:5432/test",
)

from app.database import get_conn
from app.workers import repository as workers_repo
from app.workers.router import router
from app.workers.schemas import WorkerRegister


WORKER_TOKEN = "test-worker-token"


@pytest.fixture
def conn():
    return MagicMock()


@pytest.fixture
def client(conn, monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN", WORKER_TOKEN)

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_conn] = lambda: conn

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture
def worker():
    now = datetime.now(timezone.utc)

    return {
        "worker_id": "test-worker",
        "platform": "linux",
        "architecture": "x86_64",
        "runtime": "python",
        "agent_version": "0.1.0",
        "max_concurrent_jobs": 1,
        "capabilities": {"cpu": True},
        "metadata": {"hostname": "test-host"},
        "last_seen_at": now,
        "updated_at": now,
        "status": "ONLINE",
    }


@pytest.fixture
def auth_headers():
    return {"Authorization": f"Bearer {WORKER_TOKEN}"}


# ---------------------------------------------------------------------------
# Worker registry
# ---------------------------------------------------------------------------


def test_list_workers(client, auth_headers, worker, monkeypatch):
    monkeypatch.setattr(
        workers_repo,
        "list_workers",
        lambda conn, limit, offset: [worker],
    )

    response = client.get("/workers", headers=auth_headers)

    assert response.status_code == 200

    data = response.json()
    assert len(data) == 1
    assert data[0]["worker_id"] == "test-worker"
    assert data[0]["status"] == "ONLINE"
    assert data[0]["agent_version"] == "0.1.0"
    assert data[0]["max_concurrent_jobs"] == 1
    assert data[0]["capabilities"] == {"cpu": True}
    assert data[0]["metadata"] == {"hostname": "test-host"}


def test_list_workers_pagination(client, auth_headers, monkeypatch):
    def mock_list_workers(conn, limit, offset):
        assert limit == 10
        assert offset == 20
        return []

    monkeypatch.setattr(workers_repo, "list_workers", mock_list_workers)

    response = client.get(
        "/workers?limit=10&offset=20",
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json() == []


def test_list_workers_rejects_invalid_pagination(client, auth_headers):
    response = client.get(
        "/workers?limit=1000",
        headers=auth_headers,
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Worker details
# ---------------------------------------------------------------------------


def test_get_worker(client, auth_headers, worker, monkeypatch):
    monkeypatch.setattr(
        workers_repo,
        "get_worker",
        lambda conn, worker_id: worker if worker_id == "test-worker" else None,
    )

    response = client.get("/workers/test-worker", headers=auth_headers)

    assert response.status_code == 200

    data = response.json()
    assert data["worker_id"] == "test-worker"
    assert data["status"] == "ONLINE"
    assert data["agent_version"] == "0.1.0"
    assert data["max_concurrent_jobs"] == 1
    assert data["metadata"] == {"hostname": "test-host"}


def test_get_unknown_worker(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        workers_repo,
        "get_worker",
        lambda conn, worker_id: None,
    )

    response = client.get("/workers/unknown-worker", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["detail"] == "worker not found"


# ---------------------------------------------------------------------------
# Worker jobs
# ---------------------------------------------------------------------------


def test_get_worker_jobs(client, auth_headers, worker, monkeypatch):
    calls = {}

    def mock_get_worker(conn, worker_id):
        return worker

    def mock_list_worker_jobs(conn, worker_id, limit, offset):
        calls["worker_id"] = worker_id
        calls["limit"] = limit
        calls["offset"] = offset
        return []

    monkeypatch.setattr(workers_repo, "get_worker", mock_get_worker)
    monkeypatch.setattr(
        workers_repo,
        "list_worker_jobs",
        mock_list_worker_jobs,
    )

    response = client.get(
        "/workers/test-worker/jobs?limit=25&offset=5",
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json() == []

    assert calls == {
        "worker_id": "test-worker",
        "limit": 25,
        "offset": 5,
    }


def test_get_jobs_for_unknown_worker(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        workers_repo,
        "get_worker",
        lambda conn, worker_id: None,
    )

    response = client.get(
        "/workers/unknown-worker/jobs",
        headers=auth_headers,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "worker not found"


# ---------------------------------------------------------------------------
# Worker online/offline status
# ---------------------------------------------------------------------------


def test_worker_offline_status(client, auth_headers, worker, monkeypatch):
    offline_worker = {
        **worker,
        "last_seen_at": datetime.now(timezone.utc) - timedelta(minutes=5),
        "status": "OFFLINE",
    }

    monkeypatch.setattr(
        workers_repo,
        "get_worker",
        lambda conn, worker_id: offline_worker,
    )

    response = client.get("/workers/test-worker", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["status"] == "OFFLINE"


def test_worker_online_status(client, auth_headers, worker, monkeypatch):
    monkeypatch.setattr(
        workers_repo,
        "get_worker",
        lambda conn, worker_id: worker,
    )

    response = client.get("/workers/test-worker", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["status"] == "ONLINE"


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


def test_workers_require_authentication(client):
    response = client.get("/workers")

    assert response.status_code == 401


def test_workers_reject_invalid_token(client):
    response = client.get(
        "/workers",
        headers={"Authorization": "Bearer wrong-token"},
    )

    assert response.status_code == 401


# ---------------------------------------------------------------------------
# Worker concurrency configuration
# ---------------------------------------------------------------------------


def test_worker_concurrency_defaults_to_one():
    payload = WorkerRegister(
        worker_id="test-worker",
        platform="linux",
        architecture="x86_64",
        runtime="python",
    )

    assert payload.max_concurrent_jobs == 1


def test_worker_concurrency_accepts_custom_limit():
    payload = WorkerRegister(
        worker_id="test-worker",
        platform="linux",
        architecture="x86_64",
        runtime="python",
        max_concurrent_jobs=4,
    )

    assert payload.max_concurrent_jobs == 4


@pytest.mark.parametrize("limit", [0, 65, -1])
def test_worker_concurrency_rejects_invalid_limit(limit):
    with pytest.raises(ValidationError):
        WorkerRegister(
            worker_id="test-worker",
            platform="linux",
            architecture="x86_64",
            runtime="python",
            max_concurrent_jobs=limit,
        )


# ---------------------------------------------------------------------------
# Worker Heartbeat ram and vram
# ---------------------------------------------------------------------------

def test_heartbeat_updates_ram_and_vram(
    client, auth_headers, conn, monkeypatch
):
    calls = {}

    def mock_touch_worker(
        conn,
        worker_id,
        available_memory_mb=None,
        available_vram_mb=None,
    ):
        calls.update({
            "worker_id": worker_id,
            "available_memory_mb": available_memory_mb,
            "available_vram_mb": available_vram_mb,
        })
        return {"worker_id": worker_id}

    monkeypatch.setattr(
        workers_repo,
        "touch_worker",
        mock_touch_worker,
    )

    response = client.post(
        "/workers/test-worker/heartbeat",
        headers=auth_headers,
        json={
            "available_memory_mb": 4096,
            "available_vram_mb": 3072,
        },
    )

    assert response.status_code == 204
    assert calls == {
        "worker_id": "test-worker",
        "available_memory_mb": 4096,
        "available_vram_mb": 3072,
    }
    conn.commit.assert_called_once()


def test_heartbeat_accepts_missing_vram(
    client, auth_headers, monkeypatch
):
    calls = {}

    def mock_touch_worker(
        conn,
        worker_id,
        available_memory_mb=None,
        available_vram_mb=None,
    ):
        calls["available_vram_mb"] = available_vram_mb
        return {"worker_id": worker_id}

    monkeypatch.setattr(
        workers_repo,
        "touch_worker",
        mock_touch_worker,
    )

    response = client.post(
        "/workers/test-worker/heartbeat",
        headers=auth_headers,
        json={"available_memory_mb": 4096},
    )

    assert response.status_code == 204
    assert calls["available_vram_mb"] is None


def test_complete_artifact_upload_verifies_actual_content(
    client, auth_headers, conn, monkeypatch
):
    payload = b"trained model artifact"
    digest = hashlib.sha256(payload).hexdigest()

    job = {
        "job_id": 42,
        "worker_id": "test-worker",
        "job_status": "RUNNING",
        "attempt": 1,
    }

    artifact = {
        "artifact_id": 123,
        "job_id": 42,
        "worker_id": "test-worker",
        "attempt": 1,
        "name": "model.npz",
        "artifact_type": "model",
        "object_key": "jobs/42/attempts/1/model.npz",
        "size_bytes": len(payload),
        "sha256": digest,
        "upload_status": "PENDING",
    }

    uploaded = {
        **artifact,
        "upload_status": "UPLOADED",
        "uploaded_at": datetime.now(timezone.utc),
    }

    class FakeStorage:
        def verify_object(self, object_key):
            assert object_key == artifact["object_key"]
            return {
                "ContentLength": len(payload),
                "SHA256": digest,
            }

    monkeypatch.setattr(
        jobs_repo,
        "get_job",
        lambda conn, job_id: job,
    )
    monkeypatch.setattr(
        workers_repo,
        "get_job_artifact",
        lambda *args: artifact,
    )
    monkeypatch.setattr(
        workers_repo,
        "mark_job_artifact_uploaded",
        lambda *args: uploaded,
    )
    monkeypatch.setattr(
        "app.workers.router.get_s3_storage",
        lambda: FakeStorage(),
    )

    response = client.post(
        "/workers/test-worker/jobs/42/artifacts/123/complete",
        headers=auth_headers,
    )

    assert response.status_code == 200

    data = response.json()

    assert data["artifact_id"] == 123
    assert data["upload_status"] == "UPLOADED"
    assert data["sha256"] == digest

    conn.commit.assert_called_once()


def test_complete_artifact_upload_rejects_checksum_mismatch(
    client, auth_headers, conn, monkeypatch
):
    payload = b"expected model content"
    digest = hashlib.sha256(payload).hexdigest()

    job = {
        "job_id": 42,
        "worker_id": "test-worker",
        "job_status": "RUNNING",
        "attempt": 1,
    }

    artifact = {
        "artifact_id": 123,
        "job_id": 42,
        "worker_id": "test-worker",
        "attempt": 1,
        "name": "model.npz",
        "artifact_type": "model",
        "object_key": "jobs/42/attempts/1/model.npz",
        "size_bytes": len(payload),
        "sha256": digest,
        "upload_status": "PENDING",
    }

    class FakeStorage:
        def verify_object(self, object_key):
            return {
                "ContentLength": len(payload),
                "SHA256": "0" * 64,
            }

    monkeypatch.setattr(
        jobs_repo,
        "get_job",
        lambda conn, job_id: job,
    )
    monkeypatch.setattr(
        workers_repo,
        "get_job_artifact",
        lambda *args: artifact,
    )

    failed = MagicMock(return_value=artifact)

    monkeypatch.setattr(
        workers_repo,
        "mark_job_artifact_failed",
        failed,
    )

    uploaded = MagicMock()

    monkeypatch.setattr(
        workers_repo,
        "mark_job_artifact_uploaded",
        uploaded,
    )

    monkeypatch.setattr(
        "app.workers.router.get_s3_storage",
        lambda: FakeStorage(),
    )

    response = client.post(
        "/workers/test-worker/jobs/42/artifacts/123/complete",
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "uploaded artifact failed integrity verification"
    )

    failed.assert_called_once()
    uploaded.assert_not_called()
    conn.commit.assert_called_once()
