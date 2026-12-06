from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import parse_fernet_keys

_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)

# Precomputed valid Argon2id hash used for constant-time dummy verification when email is unknown.
_DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash("timing-attack-mitigation-dummy-secret")


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str, candidate_password: str) -> bool:
    """Verify password against an Argon2id hash safely."""
    try:
        return _PASSWORD_HASHER.verify(password_hash, candidate_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def dummy_verify_password(candidate_password: str) -> None:
    """Run an Argon2id verification against a dummy hash to equalize unknown-user timing."""
    verify_password(_DUMMY_PASSWORD_HASH, candidate_password)


def generate_session_token() -> str:
    """Generate a high-entropy URL-safe opaque session token."""
    return secrets.token_urlsafe(32)


def hash_session_token(token: str, secret: str) -> str:
    """Derive a non-reversible keyed HMAC-SHA256 digest of a session token for DB storage."""
    return hmac.new(secret.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_ip(ip_address: str | None, secret: str) -> str | None:
    """Compute a short keyed hash of an IP for audit correlation without storing raw PII."""
    if not ip_address:
        return None
    digest = hmac.new(
        secret.encode("utf-8"),
        ip_address.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest[:24]


class SecretBox:
    """Envelope encryption wrapper for broker/AI secrets supporting MultiFernet key rotation."""

    def __init__(self, fernet_key: str) -> None:
        keys = parse_fernet_keys(fernet_key)
        self._fernet = MultiFernet([Fernet(k.encode("utf-8")) for k in keys])

    def encrypt_secret(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt_secret(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt secret with configured key") from exc

    def rotate_secret(self, ciphertext: str) -> str:
        try:
            return self._fernet.rotate(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to rotate secret with configured key") from exc

    @staticmethod
    def mask_secret(plaintext: str, visible_suffix: int = 4) -> str:
        if len(plaintext) <= visible_suffix:
            return "*" * len(plaintext)
        return f"{'*' * max(4, len(plaintext) - visible_suffix)}{plaintext[-visible_suffix:]}"


class SlidingWindowRateLimiter:
    """Async-safe sliding window rate limiter for auth and sensitive endpoints."""

    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check_and_record(self, key: str) -> tuple[bool, int]:
        """Record an attempt and return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self._window_seconds
        async with self._lock:
            if len(self._events) > 512:
                stale_keys = [
                    k
                    for k, q in self._events.items()
                    if not q or q[-1] <= cutoff
                ]
                for k in stale_keys:
                    self._events.pop(k, None)

            bucket = self._events[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_attempts:
                retry_after = max(1, int(bucket[0] + self._window_seconds - now) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    async def reset(self, key: str) -> None:
        async with self._lock:
            self._events.pop(key, None)
