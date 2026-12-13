import os
import re
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit

import hashlib

import boto3
from botocore.config import Config


SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class S3ConfigurationError(RuntimeError):
    """S3 configuration is missing or invalid."""


@dataclass(frozen=True)
class S3Settings:
    internal_endpoint_url: str
    presign_endpoint_url: str
    bucket: str
    region: str
    access_key_id: str
    secret_access_key: str
    presign_ttl_seconds: int = 900

    @classmethod
    def from_env(cls) -> "S3Settings":
        required = {
            "S3_INTERNAL_ENDPOINT_URL": os.getenv(
                "S3_INTERNAL_ENDPOINT_URL"
            ),
            "S3_BUCKET": os.getenv("S3_BUCKET"),
            "S3_ACCESS_KEY_ID": os.getenv("S3_ACCESS_KEY_ID"),
            "S3_SECRET_ACCESS_KEY": os.getenv("S3_SECRET_ACCESS_KEY"),
        }

        missing = [
            name for name, value in required.items()
            if not value
        ]

        if missing:
            raise S3ConfigurationError(
                f"Missing S3 configuration: {', '.join(missing)}"
            )

        internal = required["S3_INTERNAL_ENDPOINT_URL"]

        presign = (
            os.getenv("S3_PRESIGN_ENDPOINT_URL")
            or internal
        )

        for name, endpoint in (
            ("S3_INTERNAL_ENDPOINT_URL", internal),
            ("S3_PRESIGN_ENDPOINT_URL", presign),
        ):
            parsed = urlsplit(endpoint)

            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise S3ConfigurationError(
                    f"{name} must be a valid HTTP or HTTPS URL"
                )

        ttl = int(os.getenv("S3_PRESIGN_TTL_SECONDS", "900"))

        if not 60 <= ttl <= 604800:
            raise S3ConfigurationError(
                "S3_PRESIGN_TTL_SECONDS must be between 60 and 604800"
            )

        return cls(
            internal_endpoint_url=internal,
            presign_endpoint_url=presign,
            bucket=required["S3_BUCKET"],
            region=os.getenv("S3_REGION", "us-east-1"),
            access_key_id=required["S3_ACCESS_KEY_ID"],
            secret_access_key=required["S3_SECRET_ACCESS_KEY"],
            presign_ttl_seconds=ttl,
        )


class S3Storage:
    """S3-compatible storage client for Scribbles artifacts."""

    def __init__(self, settings: S3Settings):
        self.settings = settings

        config = Config(
            signature_version="s3v4",
            s3={
                "addressing_style": "path",
            },
            connect_timeout=5,
            read_timeout=15,
            retries={
                "mode": "standard",
                "max_attempts": 3,
            },
        )

        session = boto3.session.Session(
            aws_access_key_id=settings.access_key_id,
            aws_secret_access_key=settings.secret_access_key,
            region_name=settings.region,
        )

        common = {
            "service_name": "s3",
            "config": config,
        }

        # Used by the API for internal Silo operations.
        self.client = session.client(
            endpoint_url=settings.internal_endpoint_url,
            **common,
        )

        # Used only to generate URLs workers can reach.
        self.presign_client = session.client(
            endpoint_url=settings.presign_endpoint_url,
            **common,
        )

    @property
    def bucket(self) -> str:
        return self.settings.bucket

    def create_upload_url(
        self,
        object_key: str,
        content_type: str,
        sha256: str | None = None,
        expires_in: int | None = None,
    ) -> dict:
        if not object_key or object_key.startswith("/"):
            raise ValueError("Invalid S3 object key")

        params = {
            "Bucket": self.bucket,
            "Key": object_key,
            "ContentType": content_type,
        }

        headers = {
            "Content-Type": content_type,
        }

        if sha256 is not None:
            if not SHA256_PATTERN.fullmatch(sha256):
                raise ValueError("Invalid SHA-256 digest")

            params["Metadata"] = {
                "sha256": sha256,
            }

            headers["x-amz-meta-sha256"] = sha256

        ttl = expires_in or self.settings.presign_ttl_seconds

        url = self.presign_client.generate_presigned_url(
            ClientMethod="put_object",
            Params=params,
            ExpiresIn=ttl,
            HttpMethod="PUT",
        )

        return {
            "url": url,
            "method": "PUT",
            "headers": headers,
            "expires_in": ttl,
        }

    def head_object(self, object_key: str) -> dict:
        return self.client.head_object(
            Bucket=self.bucket,
            Key=object_key,
        )

    def delete_object(self, object_key: str) -> None:
        self.client.delete_object(
            Bucket=self.bucket,
            Key=object_key,
        )

    def verify_object(
        self,
        object_key: str,
        chunk_size: int = 1024 * 1024,
    ) -> dict:
        """Stream an object and independently calculate its SHA-256."""

        response = self.client.get_object(
            Bucket=self.bucket,
            Key=object_key,
        )

        body = response["Body"]
        digest = hashlib.sha256()
        actual_size = 0

        try:
            while chunk := body.read(chunk_size):
                digest.update(chunk)
                actual_size += len(chunk)
        finally:
            body.close()

        return {
            "ContentLength": actual_size,
            "SHA256": digest.hexdigest(),
        }

    def check_connection(self) -> None:
        """Verify that the configured bucket is accessible."""
        self.client.head_bucket(Bucket=self.bucket)


@lru_cache(maxsize=1)
def get_s3_storage() -> S3Storage:
    """Return the process-wide S3 storage client."""
    return S3Storage(S3Settings.from_env())
