from __future__ import annotations

import base64
import binascii
import hashlib
import json
import time
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

EXN_SIGN_VERSION = 1


def b64url_nopad(data: bytes) -> str:
    """Encode bytes using RFC 4648 urlsafe base64 without '=' padding."""
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_decode_nopad(text: str) -> bytes:
    """Decode unpadded or padded urlsafe base64 text."""
    pad_len = (-len(text)) % 4
    return base64.urlsafe_b64decode(text + ("=" * pad_len))


def load_ed25519_private_key(raw_key: str) -> Ed25519PrivateKey:
    """Parse an Ed25519 private key from PEM, 64-char hex seed, or base64/base64url seed."""
    cleaned = raw_key.strip().replace("\\n", "\n")
    if not cleaned:
        raise ValueError("Ed25519 private key cannot be empty")

    if "BEGIN" in cleaned:
        loaded = load_pem_private_key(cleaned.encode("utf-8"), password=None)
        if not isinstance(loaded, Ed25519PrivateKey):
            raise ValueError("PEM key is not an Ed25519 private key")
        return loaded

    # Hex-encoded 32-byte seed (or 64-byte expanded seed+pubkey from Exness Key Management)
    if all(ch in "0123456789abcdefABCDEF" for ch in cleaned) and len(cleaned) in (64, 128):
        return _ed25519_from_raw_bytes(bytes.fromhex(cleaned))

    # Base64 or base64url encoded 32-byte seed (or 64-byte NaCl keypair)
    for decoder in (
        lambda s: base64.b64decode(s + ("=" * ((-len(s)) % 4)), validate=True),
        b64url_decode_nopad,
    ):
        try:
            raw_bytes = decoder(cleaned)
        except (ValueError, binascii.Error):
            continue
        if len(raw_bytes) in (32, 64):
            return _ed25519_from_raw_bytes(raw_bytes)

    raise ValueError("Unsupported Ed25519 private key format")


def _ed25519_from_raw_bytes(raw_bytes: bytes) -> Ed25519PrivateKey:
    """Build an Ed25519 private key from a 32-byte seed or 64-byte seed+pubkey buffer."""
    key = Ed25519PrivateKey.from_private_bytes(raw_bytes[:32])
    if len(raw_bytes) == 64 and key.public_key().public_bytes_raw() != raw_bytes[32:]:
        raise ValueError("Invalid 64-byte Ed25519 key: public key half does not match private seed")
    return key


def build_exn_payload_bytes(
    *,
    api_key: str,
    idempotency_key: str,
    timestamp_ms: int,
    method: str,
    path_with_query: str,
    body: bytes = b"",
    sign_version: int = EXN_SIGN_VERSION,
) -> bytes:
    """Assemble canonical JSON payload bytes for EXN-DATA and EXN-SIGN per Exness API v1."""
    body_hash = b64url_nopad(hashlib.sha256(body).digest())
    payload_obj: dict[str, Any] = {
        "api_key": api_key,
        "idempotency_key": idempotency_key,
        "timestamp": timestamp_ms,
        "sign_version": sign_version,
        "method": method.upper(),
        "path": path_with_query,
        "body_hash": body_hash,
    }
    return json.dumps(payload_obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class ExnessRequestSigner:
    """Generates Exness EXN-* signed authentication headers using Ed25519."""

    def __init__(self, *, api_key: str, private_key_material: str) -> None:
        if not api_key.strip():
            raise ValueError("EXN API key cannot be empty")
        self._api_key = api_key.strip()
        self._private_key = load_ed25519_private_key(private_key_material)

    def sign_request(
        self,
        *,
        method: str,
        path_with_query: str,
        body: bytes = b"",
        idempotency_key: str = "",
        timestamp_ms: int | None = None,
    ) -> dict[str, str]:
        ts = timestamp_ms if timestamp_ms is not None else int(time.time() * 1000)
        payload_bytes = build_exn_payload_bytes(
            api_key=self._api_key,
            idempotency_key=idempotency_key,
            timestamp_ms=ts,
            method=method,
            path_with_query=path_with_query,
            body=body,
            sign_version=EXN_SIGN_VERSION,
        )
        signature_bytes = self._private_key.sign(payload_bytes)
        return {
            "EXN-API-KEY": self._api_key,
            "EXN-IDEMPOTENCY-KEY": idempotency_key,
            "EXN-TIMESTAMP": str(ts),
            "EXN-SIGN-VERSION": str(EXN_SIGN_VERSION),
            "EXN-DATA": b64url_nopad(payload_bytes),
            "EXN-SIGN": b64url_nopad(signature_bytes),
        }
