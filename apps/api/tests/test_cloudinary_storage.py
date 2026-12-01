from __future__ import annotations

import io
import logging
from typing import Any

import cloudinary.exceptions
import httpx
import pytest
from PIL import Image

from app.core.logging import REDACTED, redact_secrets_processor
from app.services.account_service import DomainError
from app.services.media_storage import CloudinaryMediaStorage, resolve_cloudinary_asset
from tests.conftest import create_test_client, make_test_settings


def _make_png_with_exif(width: int = 640, height: int = 360) -> bytes:
    img = Image.new("RGB", (width, height), color=(24, 52, 88))
    exif = Image.Exif()
    exif[0x010F] = "CameraMakeSecret"
    exif[0x0131] = "Photoshop Metadata"
    buf = io.BytesIO()
    img.save(buf, format="PNG", exif=exif.tobytes())
    return buf.getvalue()


def test_resolve_cloudinary_asset_and_secret_redaction() -> None:
    pub_id, fmt, rtype = resolve_cloudinary_asset(
        "users/u1/screenshots/abc123.jpeg", "image/jpeg"
    )
    assert pub_id == "users/u1/screenshots/abc123"
    assert fmt == "jpg"
    assert rtype == "image"

    raw_id, raw_fmt, raw_rtype = resolve_cloudinary_asset(
        "backups/u1/2026-12-01.json.gz.enc", "application/octet-stream"
    )
    assert raw_id == "backups/u1/2026-12-01.json.gz.enc"
    assert raw_fmt == ""
    assert raw_rtype == "raw"

    logger = logging.getLogger("cloudinary-test")
    redacted = redact_secrets_processor(
        logger,
        "info",
        {
            "event": "cloudinary_config",
            "cloudinary_cloud_name": "demo-cloud",
            "cloudinary_api_key": "99887766",
            "cloudinary_api_secret": "super-secret-value-xyz",
        },
    )
    assert redacted["cloudinary_cloud_name"] == "demo-cloud"
    assert redacted["cloudinary_api_key"] == REDACTED
    assert redacted["cloudinary_api_secret"] == REDACTED


@pytest.mark.asyncio
async def test_cloudinary_storage_requires_credentials_and_handles_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_storage = CloudinaryMediaStorage(make_test_settings())
    with pytest.raises(DomainError) as missing_exc:
        await empty_storage.put_bytes("users/u1/screenshots/x.png", b"abc", "image/png")
    assert missing_exc.value.status_code == 503

    settings = make_test_settings(
        cloudinary_cloud_name="demo-cloud",
        cloudinary_api_key="key-123",
        cloudinary_api_secret="secret-xyz",
    )

    def fail_upload(_file: Any, **_opts: Any) -> dict[str, Any]:
        raise cloudinary.exceptions.Error("Upload quota exceeded")

    monkeypatch.setattr("cloudinary.uploader.upload", fail_upload)
    storage = CloudinaryMediaStorage(
        settings,
        transport=httpx.MockTransport(lambda req: httpx.Response(404)),
    )
    with pytest.raises(DomainError) as upload_err:
        await storage.put_bytes("users/u1/screenshots/x.png", b"abc", "image/png")
    assert upload_err.value.status_code == 502

    with pytest.raises(DomainError) as not_found_err:
        await storage.get_bytes("users/u1/screenshots/missing.png")
    assert not_found_err.value.status_code == 404


@pytest.mark.asyncio
async def test_cloudinary_end_to_end_upload_retrieve_and_delete_workflow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test complete authenticated trade screenshot upload -> retrieve -> delete via Cloudinary."""
    bucket: dict[tuple[str, str], bytes] = {}
    destroy_calls: list[tuple[str, str]] = []

    def fake_upload(file_obj: io.BytesIO, **options: Any) -> dict[str, Any]:
        data = file_obj.read()
        public_id = str(options["public_id"])
        resource_type = str(options["resource_type"])
        assert options["type"] == "authenticated"
        assert options["cloud_name"] == "test-cloud"
        assert options["api_key"] == "cld_key_123"
        assert options["api_secret"] == "cld_secret_456"
        bucket[(public_id, resource_type)] = data
        return {
            "public_id": public_id,
            "resource_type": resource_type,
            "type": "authenticated",
            "format": options.get("format", ""),
            "bytes": len(data),
            "secure_url": f"https://res.cloudinary.com/test-cloud/{resource_type}/authenticated/{public_id}",
        }

    def fake_destroy(public_id: str, **options: Any) -> dict[str, Any]:
        resource_type = str(options.get("resource_type", "image"))
        assert options["type"] == "authenticated"
        destroy_calls.append((public_id, resource_type))
        existed = bucket.pop((public_id, resource_type), None) is not None
        return {"result": "ok" if existed else "not found"}

    def fake_download_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.cloudinary.com"
        params = dict(request.url.params)
        pub_id = params.get("public_id", "")
        assert params.get("type") == "authenticated"
        assert params.get("signature")
        for (stored_id, _rtype), payload in bucket.items():
            if stored_id == pub_id:
                return httpx.Response(200, content=payload)
        return httpx.Response(404, json={"error": {"message": "Resource not found"}})

    monkeypatch.setattr("cloudinary.uploader.upload", fake_upload)
    monkeypatch.setattr("cloudinary.uploader.destroy", fake_destroy)

    settings = make_test_settings(
        allow_open_registration=True,
        cloudinary_cloud_name="test-cloud",
        cloudinary_api_key="cld_key_123",
        cloudinary_api_secret="cld_secret_456",
    )
    cld_storage = CloudinaryMediaStorage(
        settings,
        transport=httpx.MockTransport(fake_download_handler),
    )

    async with create_test_client(
        allow_open_registration=True,
        storage_override=cld_storage,
        cloudinary_cloud_name="test-cloud",
        cloudinary_api_key="cld_key_123",
        cloudinary_api_secret="cld_secret_456",
    ) as (client, mongo_mgr, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={"email": "owner@example.com", "password": "OwnerPassword123!"},
        )
        acct = (
            await client.post("/api/v1/accounts", json={"account_name": "Main FX"})
        ).json()
        eurusd = (await client.get("/api/v1/instruments?q=EURUSD")).json()[0]
        trade = (
            await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct["id"],
                    "instrument_id": eurusd["id"],
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.0800",
                    "exit_price": "1.0840",
                    "open_time": "2026-12-01T09:00:00Z",
                    "close_time": "2026-12-01T10:00:00Z",
                },
            )
        ).json()

        # 1. Validation checks (empty & unsupported MIME type)
        empty_up = await client.post(
            "/api/v1/media/upload",
            data={"stage": "entry", "trade_id": trade["id"]},
            files={"file": ("empty.png", b"", "image/png")},
        )
        assert empty_up.status_code == 400

        bad_type = await client.post(
            "/api/v1/media/upload",
            data={"stage": "entry", "trade_id": trade["id"]},
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        assert bad_type.status_code == 415

        # 2. Valid PNG upload -> strips EXIF, saves original + WebP thumbnail in Cloudinary
        up_res = await client.post(
            "/api/v1/media/upload",
            data={
                "stage": "post_trade",
                "trade_id": trade["id"],
                "timeframe": "15m",
                "caption": "Cloudinary verified screenshot",
            },
            files={"file": ("trade.png", _make_png_with_exif(), "image/png")},
        )
        assert up_res.status_code == 201
        asset = up_res.json()
        assert "cld_secret_456" not in up_res.text
        assert "cld_key_123" not in up_res.text
        assert asset["trade_id"] == trade["id"]
        assert asset["exif_stripped"] is True
        assert asset["original_url"].endswith("/file?variant=original")
        assert asset["thumbnail_url"].endswith("/file?variant=thumbnail")

        # Verify MongoDB metadata & trade relationship preserved
        db_assets = await mongo_mgr.db["media_assets"].find({}).to_list(length=10)
        assert len(db_assets) == 1
        assert db_assets[0]["storage_provider"] == "cloudinary"
        assert db_assets[0]["cloudinary_public_id"].startswith("users/")
        assert db_assets[0]["cloudinary_thumbnail_public_id"].startswith("users/")

        trade_after_upload = (await client.get(f"/api/v1/trades/{trade['id']}")).json()
        assert trade_after_upload["trade"]["screenshot_count"] == 1

        # 3. Retrieve original & thumbnail via authenticated backend proxy
        list_res = await client.get(f"/api/v1/media?trade_id={trade['id']}")
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        orig_get = await client.get(asset["original_url"])
        assert orig_get.status_code == 200
        assert orig_get.headers["content-type"] == "image/png"
        with Image.open(io.BytesIO(orig_get.content)) as parsed_orig:
            assert parsed_orig.size == (640, 360)
            assert len(parsed_orig.getexif()) == 0

        thumb_get = await client.get(asset["thumbnail_url"])
        assert thumb_get.status_code == 200
        assert thumb_get.headers["content-type"] == "image/webp"

        # 4. Cross-user isolation & ownership checks
        await client.post("/api/v1/auth/logout")
        await client.post(
            "/api/v1/auth/register",
            json={"email": "other@example.com", "password": "OtherUserPass123!"},
        )
        assert (await client.get(asset["original_url"])).status_code == 404
        assert (await client.delete(f"/api/v1/media/{asset['id']}")).status_code == 404
        cross_trade_upload = await client.post(
            "/api/v1/media/upload",
            data={"stage": "entry", "trade_id": trade["id"]},
            files={"file": ("hack.png", _make_png_with_exif(), "image/png")},
        )
        assert cross_trade_upload.status_code == 404

        # 5. Re-login as owner and delete asset cleanly
        await client.post("/api/v1/auth/logout")
        await client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "OwnerPassword123!"},
        )
        del_res = await client.delete(f"/api/v1/media/{asset['id']}")
        assert del_res.status_code == 204
        assert len(bucket) == 0
        assert len(destroy_calls) == 2

        trade_after_delete = (await client.get(f"/api/v1/trades/{trade['id']}")).json()
        assert trade_after_delete["trade"]["screenshot_count"] == 0
        assert (await client.get(asset["original_url"])).status_code == 404
