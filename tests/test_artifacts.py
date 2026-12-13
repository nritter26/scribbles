import hashlib

import pytest

import worker.artifacts as artifacts_module
from worker.artifacts import ArtifactSink


WORKER_ID = "test-worker"
JOB_ID = 42

UPLOAD_URL = "http://silo.example:9000/scribbles-artifacts/test-object"


class FakeResponse:
    def __init__(self, payload=None):
        self.payload = payload or {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        return None


class FakeAPIClient:
    def __init__(self):
        self.posts = []

    def post(self, endpoint, json=None):
        self.posts.append({
            "endpoint": endpoint,
            "json": json,
        })

        if endpoint.endswith("/artifacts"):
            return FakeResponse({
                "artifact_id": 123,
                "attempt": 1,
                "bucket": "scribbles-artifacts",
                "object_key": "jobs/42/attempts/1/model.npz",
                "url": UPLOAD_URL,
                "method": "PUT",
                "headers": {
                    "Content-Type": json["content_type"],
                    "x-amz-meta-sha256": json["sha256"],
                },
                "expires_in": 900,
            })

        return FakeResponse()


def mock_upload_client(monkeypatch, fail=False):
    uploads = []

    class FakeUploadClient:
        def __init__(self, **kwargs):
            self.timeout = kwargs.get("timeout")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def put(self, url, content, headers):
            payload = b"".join(content)

            uploads.append({
                "url": url,
                "payload": payload,
                "headers": headers,
            })

            if fail:
                raise RuntimeError("simulated Silo upload failure")

            return FakeResponse()

    monkeypatch.setattr(
        artifacts_module.httpx,
        "Client",
        FakeUploadClient,
    )

    return uploads


def test_artifact_sink_uploads_and_completes(tmp_path, monkeypatch):
    payload = b"Scribbles model artifact test"
    artifact_path = tmp_path / "model.npz"
    artifact_path.write_bytes(payload)

    api = FakeAPIClient()
    uploads = mock_upload_client(monkeypatch)

    sink = ArtifactSink(api, WORKER_ID, JOB_ID)

    sink.add({
        "path": str(artifact_path),
        "name": "model.npz",
        "artifact_type": "model",
        "content_type": "application/octet-stream",
        "remove_after_upload": True,
    })

    assert len(uploads) == 1

    uploaded = uploads[0]

    assert uploaded["url"] == UPLOAD_URL
    assert uploaded["payload"] == payload
    assert uploaded["headers"]["Content-Length"] == str(len(payload))
    assert uploaded["headers"]["x-amz-meta-sha256"] == hashlib.sha256(
        payload
    ).hexdigest()

    # The presigned upload must not receive the worker bearer token.
    assert "Authorization" not in uploaded["headers"]

    assert api.posts[0]["endpoint"] == (
        f"/workers/{WORKER_ID}/jobs/{JOB_ID}/artifacts"
    )

    assert api.posts[0]["json"]["sha256"] == hashlib.sha256(
        payload
    ).hexdigest()

    assert api.posts[1]["endpoint"] == (
        f"/workers/{WORKER_ID}/jobs/{JOB_ID}/artifacts/123/complete"
    )

    assert not artifact_path.exists()


def test_artifact_sink_reports_upload_failure(tmp_path, monkeypatch):
    artifact_path = tmp_path / "model.npz"
    artifact_path.write_bytes(b"model data")

    api = FakeAPIClient()
    mock_upload_client(monkeypatch, fail=True)

    sink = ArtifactSink(api, WORKER_ID, JOB_ID)

    with pytest.raises(RuntimeError, match="simulated Silo upload failure"):
        sink.add({
            "path": str(artifact_path),
            "name": "model.npz",
            "artifact_type": "model",
        })

    assert api.posts[-1]["endpoint"] == (
        f"/workers/{WORKER_ID}/jobs/{JOB_ID}/artifacts/123/fail"
    )

    assert "simulated Silo upload failure" in (
        api.posts[-1]["json"]["error"]
    )

    # Failed uploads must preserve the local file.
    assert artifact_path.exists()


def test_artifact_sink_rejects_oversized_file(tmp_path, monkeypatch):
    artifact_path = tmp_path / "large.bin"
    artifact_path.write_bytes(b"too large")

    api = FakeAPIClient()
    mock_upload_client(monkeypatch)

    monkeypatch.setattr(
        artifacts_module,
        "MAX_ARTIFACT_SIZE",
        4,
    )

    sink = ArtifactSink(api, WORKER_ID, JOB_ID)

    with pytest.raises(ValueError, match="exceeds maximum size"):
        sink.add({
            "path": str(artifact_path),
            "name": "large.bin",
        })

    # Reject before requesting a presigned URL.
    assert api.posts == []
