from __future__ import annotations

import gzip
import hashlib
import json
from typing import Any

from bson import ObjectId
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel

from app.services.account_service import DomainError
from app.services.journal_service import export_full_user_backup_json


class BackupVerificationResult(BaseModel):
    valid: bool
    export_version: str
    user_id: str
    exported_at_utc: str
    sha256_plaintext: str
    collection_counts: dict[str, int]


def encrypt_backup_json(json_text: str, *, fernet_key: str) -> bytes:
    """Compress and Fernet-encrypt a full JSON backup archive."""
    compressed = gzip.compress(json_text.encode("utf-8"), compresslevel=6)
    token = Fernet(fernet_key.encode("utf-8")).encrypt(compressed)
    return token


def decrypt_and_verify_backup(
    encrypted_bytes: bytes,
    *,
    fernet_key: str,
) -> tuple[dict[str, Any], BackupVerificationResult]:
    """Decrypt and validate structure + SHA-256 checksum for restore readiness."""
    try:
        compressed = Fernet(fernet_key.encode("utf-8")).decrypt(encrypted_bytes)
        raw_json = gzip.decompress(compressed)
        parsed = json.loads(raw_json.decode("utf-8"))
    except (InvalidToken, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DomainError(
            "Unable to decrypt or parse encrypted backup archive with configured key",
            status_code=400,
        ) from exc

    if not isinstance(parsed, dict) or "export_version" not in parsed or "user_id" not in parsed:
        raise DomainError("Backup payload is missing required manifest metadata", status_code=400)

    counts = {
        key: len(val)
        for key, val in parsed.items()
        if isinstance(val, list)
    }
    sha256_hex = hashlib.sha256(raw_json).hexdigest()
    result = BackupVerificationResult(
        valid=True,
        export_version=str(parsed["export_version"]),
        user_id=str(parsed["user_id"]),
        exported_at_utc=str(parsed.get("exported_at_utc", "")),
        sha256_plaintext=sha256_hex,
        collection_counts=counts,
    )
    return parsed, result


async def create_encrypted_user_backup(
    db: Any,
    *,
    user_id: ObjectId,
    fernet_key: str,
) -> tuple[bytes, str]:
    """Generate encrypted archive bytes and its plaintext SHA-256 checksum."""
    json_text = await export_full_user_backup_json(db, user_id=user_id)
    sha256_hex = hashlib.sha256(json_text.encode("utf-8")).hexdigest()
    return encrypt_backup_json(json_text, fernet_key=fernet_key), sha256_hex
