from __future__ import annotations

import asyncio
from typing import Protocol

import boto3
from botocore.exceptions import ClientError

from app.core.config import Settings


class ObjectStorageProtocol(Protocol):
    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get_bytes(self, key: str) -> bytes: ...
    async def delete_object(self, key: str) -> None: ...


class S3ObjectStorage:
    """S3-compatible object storage adapter (MinIO locally; Cloudflare R2 / AWS S3 in cloud)."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.s3_bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=(
                settings.s3_secret_access_key.get_secret_value()
                if settings.s3_secret_access_key is not None
                else None
            ),
        )
        self._bucket_checked = False

    def _ensure_bucket_sync(self) -> None:
        if self._bucket_checked:
            return
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self._bucket)
        self._bucket_checked = True

    def _put_sync(self, key: str, data: bytes, content_type: str) -> None:
        self._ensure_bucket_sync()
        self._client.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    def _get_sync(self, key: str) -> bytes:
        res = self._client.get_object(Bucket=self._bucket, Key=key)
        body: bytes = res["Body"].read()
        return body

    def _delete_sync(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(self._put_sync, key, data, content_type)

    async def get_bytes(self, key: str) -> bytes:
        return await asyncio.to_thread(self._get_sync, key)

    async def delete_object(self, key: str) -> None:
        await asyncio.to_thread(self._delete_sync, key)


class InMemoryObjectStorage:
    """Isolated in-memory object store for test suites."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    async def get_bytes(self, key: str) -> bytes:
        if key not in self.objects:
            raise FileNotFoundError(f"Object not found: {key}")
        return self.objects[key][0]

    async def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)


def build_object_storage(settings: Settings) -> ObjectStorageProtocol:
    return S3ObjectStorage(settings)
