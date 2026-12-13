import hashlib
from io import BytesIO
from unittest.mock import MagicMock

from app.storage.s3 import S3Settings, S3Storage


def make_storage() -> S3Storage:
    settings = S3Settings(
        internal_endpoint_url="http://localhost:9000",
        presign_endpoint_url="http://localhost:9000",
        bucket="scribbles-artifacts",
        region="us-east-1",
        access_key_id="test-access-key",
        secret_access_key="test-secret-key",
    )

    storage = S3Storage(settings)
    storage.client = MagicMock()

    return storage


def test_verify_object_calculates_sha256_from_streamed_bytes():
    payload = (
        b"Scribbles Cloud artifact integrity test "
        * 1000
    )

    body = BytesIO(payload)
    storage = make_storage()

    storage.client.get_object.return_value = {
        "Body": body,
    }

    result = storage.verify_object(
        "jobs/42/attempts/1/model.npz",
        chunk_size=128,
    )

    assert result == {
        "ContentLength": len(payload),
        "SHA256": hashlib.sha256(payload).hexdigest(),
    }

    storage.client.get_object.assert_called_once_with(
        Bucket="scribbles-artifacts",
        Key="jobs/42/attempts/1/model.npz",
    )

    assert body.closed


def test_verify_object_closes_stream_when_read_fails():
    class BrokenStream:
        closed = False

        def read(self, size=-1):
            raise OSError("simulated storage read failure")

        def close(self):
            self.closed = True

    body = BrokenStream()
    storage = make_storage()

    storage.client.get_object.return_value = {
        "Body": body,
    }

    try:
        storage.verify_object("jobs/42/model.npz")
        assert False, "Expected storage read failure"
    except OSError as exc:
        assert str(exc) == "simulated storage read failure"

    assert body.closed
