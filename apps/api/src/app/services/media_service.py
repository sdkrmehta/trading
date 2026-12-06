from __future__ import annotations

import contextlib
import hashlib
import io
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from PIL import Image, ImageOps, UnidentifiedImageError

from app.models.media import MediaAssetPublic, ScreenshotStage
from app.services.account_service import DomainError, parse_oid
from app.services.audit_service import record_audit_event
from app.services.media_storage import ObjectStorageProtocol, resolve_cloudinary_asset

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_DIMENSION_PX = 8192
THUMBNAIL_MAX_WIDTH = 480
ALLOWED_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


def process_screenshot_image(raw_bytes: bytes) -> tuple[bytes, bytes, str, int, int, str]:
    """Validate an uploaded image, strip EXIF/metadata via re-encoding, and generate thumbnail."""
    if not raw_bytes:
        raise DomainError("Uploaded file is empty", status_code=400)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise DomainError("Screenshot exceeds 10 MB limit", status_code=413)

    # First verify header/dimensions and integrity before decoding full pixel buffers.
    try:
        with Image.open(io.BytesIO(raw_bytes)) as probe:
            img_format = (probe.format or "").upper()
            width, height = probe.size
            if (
                width <= 0
                or height <= 0
                or width > MAX_DIMENSION_PX
                or height > MAX_DIMENSION_PX
                or (width * height) > (MAX_DIMENSION_PX * MAX_DIMENSION_PX)
            ):
                raise DomainError(
                    f"Image dimensions must be within {MAX_DIMENSION_PX}x{MAX_DIMENSION_PX} pixels",
                    status_code=422,
                )
            probe.verify()
    except Image.DecompressionBombError as exc:
        raise DomainError(
            "Image pixel dimensions exceed safe processing limits.",
            status_code=413,
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise DomainError(
            "Invalid or unsupported image file. Allowed formats: PNG, JPEG, WebP.",
            status_code=415,
        ) from exc

    if img_format not in ALLOWED_FORMATS:
        raise DomainError(
            "Unsupported image format. Allowed formats: PNG, JPEG, WebP.",
            status_code=415,
        )

    # Re-open, normalize orientation, validate dimensions, and re-encode cleanly to strip EXIF.
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            normalized = ImageOps.exif_transpose(img)
            width, height = normalized.size
            if width <= 0 or height <= 0 or width > MAX_DIMENSION_PX or height > MAX_DIMENSION_PX:
                raise DomainError(
                    (
                        f"Image dimensions must be within "
                        f"{MAX_DIMENSION_PX}x{MAX_DIMENSION_PX} pixels"
                    ),
                    status_code=422,
                )

            out_mode = (
                "RGBA"
                if normalized.mode in ("RGBA", "LA", "P") and img_format != "JPEG"
                else "RGB"
            )
            clean_img = normalized.convert(out_mode)

            original_buf = io.BytesIO()
            if img_format == "PNG":
                clean_img.save(original_buf, format="PNG", optimize=True)
                mime_type = "image/png"
            elif img_format == "WEBP":
                clean_img.save(original_buf, format="WEBP", quality=92, method=4)
                mime_type = "image/webp"
            else:
                clean_img.save(original_buf, format="JPEG", quality=92, optimize=True)
                mime_type = "image/jpeg"

            thumb_img = clean_img.copy()
            thumb_img.thumbnail(
                (THUMBNAIL_MAX_WIDTH, THUMBNAIL_MAX_WIDTH), Image.Resampling.LANCZOS
            )
            thumb_buf = io.BytesIO()
            thumb_img.save(thumb_buf, format="WEBP", quality=82, method=4)
    except Image.DecompressionBombError as exc:
        raise DomainError(
            "Image pixel dimensions exceed safe processing limits.",
            status_code=413,
        ) from exc

    stripped_bytes = original_buf.getvalue()
    thumb_bytes = thumb_buf.getvalue()
    sha256_hash = hashlib.sha256(stripped_bytes).hexdigest()
    return stripped_bytes, thumb_bytes, mime_type, width, height, sha256_hash


def media_doc_to_public(doc: dict[str, Any]) -> MediaAssetPublic:
    media_id = str(doc["_id"])
    return MediaAssetPublic(
        id=media_id,
        user_id=str(doc["user_id"]),
        trade_id=str(doc["trade_id"]) if doc.get("trade_id") is not None else None,
        trade_plan_id=str(doc["trade_plan_id"]) if doc.get("trade_plan_id") is not None else None,
        journal_entry_id=(
            str(doc["journal_entry_id"]) if doc.get("journal_entry_id") is not None else None
        ),
        strategy_id=str(doc["strategy_id"]) if doc.get("strategy_id") is not None else None,
        stage=doc["stage"],
        timeframe=doc.get("timeframe", ""),
        caption=doc.get("caption", ""),
        mime_type=doc["mime_type"],
        width=doc["width"],
        height=doc["height"],
        size_bytes=doc["size_bytes"],
        sha256_hash=doc["sha256_hash"],
        exif_stripped=bool(doc.get("exif_stripped", True)),
        original_url=f"/api/v1/media/{media_id}/file?variant=original",
        thumbnail_url=f"/api/v1/media/{media_id}/file?variant=thumbnail",
        created_at=doc["created_at"],
    )


async def _verify_link_target(
    db: Any,
    *,
    user_id: ObjectId,
    collection: str,
    raw_id: str | None,
    label: str,
) -> ObjectId | None:
    if not raw_id:
        return None
    oid = parse_oid(raw_id, label)
    doc = await db[collection].find_one({"_id": oid, "user_id": user_id})
    if doc is None:
        raise DomainError(f"Linked {label} not found", status_code=404)
    return oid


async def upload_screenshot(
    db: Any,
    storage: ObjectStorageProtocol,
    *,
    user_id: ObjectId,
    raw_bytes: bytes,
    stage: ScreenshotStage,
    trade_id: str | None = None,
    trade_plan_id: str | None = None,
    journal_entry_id: str | None = None,
    strategy_id: str | None = None,
    timeframe: str = "",
    caption: str = "",
    request_id: str | None = None,
    ip_hash: str | None = None,
) -> MediaAssetPublic:
    trade_oid = await _verify_link_target(
        db, user_id=user_id, collection="positions_roundtrips", raw_id=trade_id, label="trade_id"
    )
    plan_oid = await _verify_link_target(
        db, user_id=user_id, collection="trade_plans", raw_id=trade_plan_id, label="trade_plan_id"
    )
    journal_oid = await _verify_link_target(
        db,
        user_id=user_id,
        collection="journal_entries",
        raw_id=journal_entry_id,
        label="journal_entry_id",
    )
    strategy_oid = await _verify_link_target(
        db, user_id=user_id, collection="strategies", raw_id=strategy_id, label="strategy_id"
    )

    stripped_bytes, thumb_bytes, mime_type, width, height, sha256_hash = process_screenshot_image(
        raw_bytes
    )

    asset_oid = ObjectId()
    ext = "png" if mime_type == "image/png" else ("webp" if mime_type == "image/webp" else "jpg")
    object_key = f"users/{user_id}/screenshots/{asset_oid}.{ext}"
    thumb_key = f"users/{user_id}/thumbnails/{asset_oid}.webp"
    cloud_pub_id, _, _ = resolve_cloudinary_asset(object_key, mime_type)
    cloud_thumb_id, _, _ = resolve_cloudinary_asset(thumb_key, "image/webp")

    await storage.put_bytes(object_key, stripped_bytes, mime_type)
    try:
        await storage.put_bytes(thumb_key, thumb_bytes, "image/webp")
    except Exception:
        with contextlib.suppress(Exception):
            await storage.delete_object(object_key)
        raise

    now = datetime.now(UTC)
    doc = {
        "_id": asset_oid,
        "user_id": user_id,
        "trade_id": trade_oid,
        "trade_plan_id": plan_oid,
        "journal_entry_id": journal_oid,
        "strategy_id": strategy_oid,
        "stage": stage,
        "timeframe": timeframe.strip()[:24],
        "caption": caption.strip()[:500],
        "storage_provider": "cloudinary",
        "object_key": object_key,
        "thumbnail_object_key": thumb_key,
        "cloudinary_public_id": cloud_pub_id,
        "cloudinary_thumbnail_public_id": cloud_thumb_id,
        "mime_type": mime_type,
        "width": width,
        "height": height,
        "size_bytes": len(stripped_bytes),
        "sha256_hash": sha256_hash,
        "exif_stripped": True,
        "created_at": now,
    }
    await db["media_assets"].insert_one(doc)

    if trade_oid is not None:
        count = await db["media_assets"].count_documents(
            {"user_id": user_id, "trade_id": trade_oid}
        )
        await db["positions_roundtrips"].update_one(
            {"_id": trade_oid, "user_id": user_id},
            {"$set": {"screenshot_count": count, "updated_at": now}},
        )

    await record_audit_event(
        db,
        user_id=user_id,
        action="media.uploaded",
        resource_type="media_asset",
        resource_id=str(asset_oid),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"stage": stage, "mime_type": mime_type, "size_bytes": len(stripped_bytes)},
    )
    return media_doc_to_public(doc)


async def list_media_assets(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str | None = None,
    trade_plan_id: str | None = None,
    journal_entry_id: str | None = None,
) -> list[MediaAssetPublic]:
    query: dict[str, Any] = {"user_id": user_id}
    if trade_id:
        query["trade_id"] = parse_oid(trade_id, "trade_id")
    if trade_plan_id:
        query["trade_plan_id"] = parse_oid(trade_plan_id, "trade_plan_id")
    if journal_entry_id:
        query["journal_entry_id"] = parse_oid(journal_entry_id, "journal_entry_id")
    docs = await db["media_assets"].find(query).sort("created_at", -1).to_list(length=200)
    return [media_doc_to_public(d) for d in docs]


async def get_media_bytes(
    db: Any,
    storage: ObjectStorageProtocol,
    *,
    user_id: ObjectId,
    media_id: str,
    variant: str = "original",
) -> tuple[bytes, str]:
    oid = parse_oid(media_id, "media_id")
    doc = await db["media_assets"].find_one({"_id": oid, "user_id": user_id})
    if doc is None:
        raise DomainError("Screenshot not found", status_code=404)
    key = doc["thumbnail_object_key"] if variant == "thumbnail" else doc["object_key"]
    mime = "image/webp" if variant == "thumbnail" else doc["mime_type"]
    try:
        data = await storage.get_bytes(key)
    except FileNotFoundError as exc:
        raise DomainError("Screenshot asset not found in storage", status_code=404) from exc
    return data, mime


async def delete_media_asset(
    db: Any,
    storage: ObjectStorageProtocol,
    *,
    user_id: ObjectId,
    media_id: str,
    request_id: str | None = None,
    ip_hash: str | None = None,
) -> None:
    oid = parse_oid(media_id, "media_id")
    doc = await db["media_assets"].find_one({"_id": oid, "user_id": user_id})
    if doc is None:
        raise DomainError("Screenshot not found", status_code=404)

    await storage.delete_object(doc["object_key"])
    await storage.delete_object(doc["thumbnail_object_key"])
    await db["media_assets"].delete_one({"_id": oid, "user_id": user_id})

    if doc.get("trade_id") is not None:
        count = await db["media_assets"].count_documents(
            {"user_id": user_id, "trade_id": doc["trade_id"]}
        )
        await db["positions_roundtrips"].update_one(
            {"_id": doc["trade_id"], "user_id": user_id},
            {"$set": {"screenshot_count": count, "updated_at": datetime.now(UTC)}},
        )

    await record_audit_event(
        db,
        user_id=user_id,
        action="media.deleted",
        resource_type="media_asset",
        resource_id=media_id,
        request_id=request_id,
        ip_hash=ip_hash,
    )
