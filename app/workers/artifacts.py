import hashlib
import logging
import mimetypes
from pathlib import Path
from typing import BinaryIO, Iterator

import httpx

log = logging.getLogger("worker.artifacts")

CHUNK_SIZE = 1024 * 1024
MAX_ARTIFACT_SIZE = 5 * 1024 * 1024 * 1024


def _hash_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0

    with path.open("rb") as source:
        while chunk := source.read(CHUNK_SIZE):
            digest.update(chunk)
            size += len(chunk)

    return size, digest.hexdigest()


def _file_chunks(source: BinaryIO) -> Iterator[bytes]:
    while chunk := source.read(CHUNK_SIZE):
        yield chunk


class ArtifactSink:
    """Upload trainer artifacts through API-issued presigned URLs"""

    def __init__(
        self,
        client: httpx.Client,
        worker_id: str,
        job_id: int,
    ):
        self.client = client
        self.worker_id = worker_id
        self.job_id = job_id

    def add(self, artifact: dict) -> None:
        raw_path = artifact.get("path")

        if not isinstance(raw_path, str) or not raw_path:
            raise ValueError("artifact event requires a file path")

        path = Path(raw_path).expanduser()

        if path.is_symlink() or not path.is_file():
            raise ValueError(f"artifact is not a regular file: {path}")

        name = artifact.get("name") or path.name
        artifact_type = artifact.get("artifact_type", "output")
        content_type = (
            artifact.get("content_type")
            or mimetypes.guess_type(name)[0]
            or "application/octet-stream"
        )

        size_bytes, sha256 = _hash_file(path)

        if size_bytes > MAX_ARTIFACT_SIZE:
            raise ValueError(
                f"artifact exceeds maximum size of "
                f"{MAX_ARTIFACT_SIZE} bytes"
            )

        endpoint = (
            f"/workers/{self.worker_id}/jobs/{self.job_id}/artifacts"
        )

        response = self.client.post(
            endpoint,
            json={
                "name": name,
                "artifact_type": artifact_type,
                "content_type": content_type,
                "size_bytes": size_bytes,
                "sha256": sha256,
            },
        )
        response.raise_for_status()

        upload = response.json()
        artifact_id = upload["artifact_id"]

        try:
            headers = dict(upload["headers"])
            headers["Content-Length"] = str(size_bytes)

            # Deliberately use a separate client. The worker's bearer token
            # must never be sent to the S3 presigned URL
            timeout = httpx.Timeout(
                connect=10,
                read=300,
                write=300,
                pool=10,
            )

            with path.open("rb") as source:
                with httpx.Client(timeout=timeout) as upload_client:
                    result = upload_client.put(
                        upload["url"],
                        content=_file_chunks(source),
                        headers=headers,
                    )
                    result.raise_for_status()

            complete_endpoint = (
                f"/workers/{self.worker_id}/jobs/{self.job_id}"
                f"/artifacts/{artifact_id}/complete"
            )

            completed = self.client.post(complete_endpoint)
            completed.raise_for_status()

            log.info(
                "uploaded artifact %s for job %s (%d bytes)",
                name,
                self.job_id,
                size_bytes,
            )

            if artifact.get("remove_after_upload"):
                path.unlink(missing_ok=True)

        except Exception as exc:
            fail_endpoint = (
                f"/workers/{self.worker_id}/jobs/{self.job_id}"
                f"/artifacts/{artifact_id}/fail"
            )

            try:
                failed = self.client.post(
                    fail_endpoint,
                    json={"error": str(exc)[:2000]},
                )

                if failed.status_code not in (204, 409):
                    failed.raise_for_status()

            except Exception:
                log.exception(
                    "could not report artifact %s failure",
                    artifact_id,
                )

            raise
