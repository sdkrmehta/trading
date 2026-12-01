from __future__ import annotations

import logging
from decimal import Decimal

import pytest
from bson.decimal128 import Decimal128
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings
from app.core.decimal_utils import decimal_to_str, to_decimal, to_decimal128
from app.core.logging import REDACTED, redact_secrets_processor
from app.core.security import SecretBox


def test_production_rejects_placeholder_secrets_and_wildcard_cors() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="production",
            session_secret="dev-only-insecure-session-secret-change-me-32chars",
            credentials_encryption_key="bG9jYWwtZGV2LWZlcm5ldC1rZXktMzItYnl0ZXMtMDA=",
            allowed_origins="https://journal.example.com",
        )

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="staging",
            session_secret="a" * 40,
            credentials_encryption_key="cmVhbC1zdGFnaW5nLTMyLWJ5dGUtZmVybmV0LWtleQ==",
            allowed_origins="*",
        )


def test_production_accepts_strong_config_and_enforces_secure_cookies() -> None:
    prod_key = Fernet.generate_key().decode("utf-8")
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="production",
        session_secret="strong-production-random-session-secret-64-chars-xyz",
        credentials_encryption_key=prod_key,
        allowed_origins="https://app.example.com",
    )
    assert settings.effective_cookie_secure is True
    assert settings.effective_log_format == "json"
    assert settings.cors_origins == ["https://app.example.com"]


def test_decimal_utils_preserve_exact_precision_and_reject_floats() -> None:
    with pytest.raises(TypeError):
        to_decimal(0.1)  # type: ignore[arg-type]

    with pytest.raises(TypeError):
        to_decimal128(12.34)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        to_decimal("NaN")

    d128 = to_decimal128("10845.2500")
    assert isinstance(d128, Decimal128)
    assert to_decimal(d128) == Decimal("10845.2500")
    assert decimal_to_str(d128) == "10845.25"
    assert decimal_to_str(Decimal("-0.00")) == "0"


def test_secret_box_round_trip_and_masking() -> None:
    box = SecretBox("bG9jYWwtZGV2LWZlcm5ldC1rZXktMzItYnl0ZXMtMDA=")
    plaintext = "exn_private_ed25519_key_material_9988"
    encrypted = box.encrypt_secret(plaintext)
    assert encrypted != plaintext
    assert box.decrypt_secret(encrypted) == plaintext
    assert box.mask_secret(plaintext).endswith("9988")
    assert "private" not in box.mask_secret(plaintext)


def test_logging_redacts_secrets_and_connection_strings() -> None:
    logger = logging.getLogger("test")
    payload = {
        "event": "sync_error",
        "password": "my-secret-password",
        "exn-sign": "base64-signature",
        "nested": {
            "api_key": "exnsk_live_123456",
            "header": "Bearer supersecrettoken123",
            "uri": "mongodb+srv://trader:s3cr3tPass@cluster0.mongodb.net/db",
        },
    }
    redacted = redact_secrets_processor(logger, "info", payload)
    assert redacted["password"] == REDACTED
    assert redacted["exn-sign"] == REDACTED
    assert redacted["nested"]["api_key"] == REDACTED
    assert REDACTED in redacted["nested"]["header"]
    assert "supersecrettoken123" not in redacted["nested"]["header"]
    assert "s3cr3tPass" not in redacted["nested"]["uri"]
    assert f":{REDACTED}@" in redacted["nested"]["uri"]
