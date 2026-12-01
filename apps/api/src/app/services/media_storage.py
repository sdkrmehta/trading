from __future__ import annotations

import asyncio
import io
import posixpath
import time
from typing import Any, Literal, Protocol

import cloudinary
import cloudinary.exceptions
import cloudinary.uploader
import cloudinary.utils
import httpx
import structlog

from app.core.config import Settings
from app.services.account_service import DomainError

logger = structlog.get_logger(__name__)


class ObjectStorageProtocol(Protocol):
    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get_bytes(self, key: str) -> bytes: ...
    async def delete_object(self, key: str) -> None: ...


def resolve_cloudinary_asset(
    key: str,
    content_type: str | None = None,
) -> tuple[str, str, Literal["image", "raw"]]:
    """Map an internal asset key into Cloudinary (public_id, format, resource_type)."""
    clean_key = key.strip().lstrip("/")
    _, raw_ext = posixpath.splitext(clean_key)
    ext = raw_ext.lstrip(".").lower()
    is_image = bool(content_type and content_type.startswith("image/")) or ext in (
        "png",
        "jpg",
        "jpeg",
        "webp",
    )
    if is_image:
        public_id = clean_key[: -len(raw_ext)] if raw_ext else clean_key
        fmt = "jpg" if ext == "jpeg" else (ext or "png")
        return public_id, fmt, "image"
    return clean_key, "", "raw"


class CloudinaryMediaStorage:
    """Server-side Cloudinary asset storage for screenshots and encrypted raw backups."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._cloud_name = (settings.cloudinary_cloud_name or "").strip()
        self._api_key = (
            settings.cloudinary_api_key.get_secret_value().strip()
            if settings.cloudinary_api_key is not None
            else ""
        )
        self._api_secret = (
            settings.cloudinary_api_secret.get_secret_value().strip()
            if settings.cloudinary_api_secret is not None
            else ""
        )
        self._transport = transport
        if self._cloud_name and self._api_key and self._api_secret:
            cloudinary.config(
                cloud_name=self._cloud_name,
                api_key=self._api_key,
                api_secret=self._api_secret,
                secure=True,
            )

    def _require_credentials(self) -> tuple[str, str, str]:
        if not (self._cloud_name and self._api_key and self._api_secret):
            raise DomainError(
                "Cloudinary credentials (CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, "
                "CLOUDINARY_API_SECRET) are not configured.",
                status_code=503,
            )
        return self._cloud_name, self._api_key, self._api_secret

    def _put_sync(self, key: str, data: bytes, content_type: str) -> None:
        cloud_name, api_key, api_secret = self._require_credentials()
        public_id, fmt, resource_type = resolve_cloudinary_asset(key, content_type)
        options: dict[str, Any] = {
            "public_id": public_id,
            "resource_type": resource_type,
            "type": "authenticated",
            "overwrite": True,
            "invalidate": True,
            "use_filename": False,
            "unique_filename": False,
            "cloud_name": cloud_name,
            "api_key": api_key,
            "api_secret": api_secret,
        }
        if resource_type == "image" and fmt:
            options["format"] = fmt

        try:
            result = cloudinary.uploader.upload(io.BytesIO(data), **options)
        except (cloudinary.exceptions.Error, OSError, ValueError) as exc:
            logger.warning("Cloudinary upload error", key=key, error=str(exc))
            raise DomainError(
                f"Failed to upload asset to Cloudinary: {exc}",
                status_code=502,
            ) from exc

        if not isinstance(result, dict) or not result.get("public_id"):
            raise DomainError("Cloudinary upload returned an unexpected response", status_code=502)

    def _delete_sync(self, key: str) -> None:
        cloud_name, api_key, api_secret = self._require_credentials()
        public_id, _fmt, resource_type = resolve_cloudinary_asset(key)
        try:
            result = cloudinary.uploader.destroy(
                public_id,
                resource_type=resource_type,
                type="authenticated",
                invalidate=True,
                cloud_name=cloud_name,
                api_key=api_key,
                api_secret=api_secret,
            )
        except (cloudinary.exceptions.Error, OSError, ValueError) as exc:
            logger.warning("Cloudinary delete error", key=key, error=str(exc))
            raise DomainError(
                f"Failed to delete asset from Cloudinary: {exc}",
                status_code=502,
            ) from exc

        status = str(result.get("result", "")).lower() if isinstance(result, dict) else ""
        if status not in ("ok", "not found"):
            raise DomainError(
                f"Unexpected Cloudinary delete result: {status or 'unknown'}",
                status_code=502,
            )

    def build_signed_download_url(self, key: str, *, ttl_seconds: int = 300) -> str:
        """Build a short-lived server-signed Cloudinary authenticated download URL."""
        cloud_name, api_key, api_secret = self._require_credentials()
        public_id, fmt, resource_type = resolve_cloudinary_asset(key)
        expires_at = int(time.time()) + max(30, ttl_seconds)
        return str(
            cloudinary.utils.private_download_url(
                public_id,
                fmt,
                resource_type=resource_type,
                type="authenticated",
                expires_at=expires_at,
                cloud_name=cloud_name,
                api_key=api_key,
                api_secret=api_secret,
            )
        )

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(self._put_sync, key, data, content_type)

    async def get_bytes(self, key: str) -> bytes:
        signed_url = self.build_signed_download_url(key, ttl_seconds=300)
        async with httpx.AsyncClient(
            timeout=20.0,
            transport=self._transport,
            follow_redirects=True,
        ) as client:
            try:
                response = await client.get(signed_url)
            except httpx.HTTPError as exc:
                logger.warning("Cloudinary download network failure", key=key, error=str(exc))
                raise DomainError(
                    "Unable to fetch media asset from Cloudinary",
                    status_code=502,
                ) from exc

        if response.status_code == 404:
            raise DomainError("Media asset not found in Cloudinary storage", status_code=404)
        if response.status_code >= 400:
            logger.warning(
                "Cloudinary download HTTP error",
                key=key,
                status_code=response.status_code,
            )
            raise DomainError(
                f"Failed to retrieve asset from Cloudinary (status {response.status_code})",
                status_code=502,
            )
        return response.content

    async def delete_object(self, key: str) -> None:
        await asyncio.to_thread(self._delete_sync, key)


class InMemoryObjectStorage:
    """Isolated in-memory storage double for fast unit tests."""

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
    return CloudinaryMediaStorage(settings)
