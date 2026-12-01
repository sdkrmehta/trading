from __future__ import annotations

import io
import re
from typing import Any

from PIL import Image

MAX_VISION_EDGE_PX = 1600
MAX_IMAGES_PER_REVIEW = 4

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER_OR_KEY_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9\-._~+/]+=*|AIza[0-9A-Za-z\-_]{20,}|sk-[A-Za-z0-9\-_]{16,}|gsk_[A-Za-z0-9\-_]{16,})",
    re.IGNORECASE,
)


def prepare_vision_derivative(raw_bytes: bytes) -> tuple[bytes, str]:
    """Compress and cap resolution of an already-EXIF-stripped image for vision API inference."""
    with Image.open(io.BytesIO(raw_bytes)) as img:
        working = img.convert("RGB")
        width, height = working.size
        longest = max(width, height)
        if longest > MAX_VISION_EDGE_PX:
            scale = MAX_VISION_EDGE_PX / float(longest)
            new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
            working = working.resize(new_size, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        working.save(buf, format="JPEG", quality=85, optimize=True)
    return buf.getvalue(), "image/jpeg"


def redact_sensitive_text(text: str, forbidden_tokens: list[str] | None = None) -> tuple[str, bool]:
    """Scrub emails, API keys, and account numbers from untrusted text."""
    changed = False
    cleaned = text
    if _EMAIL_RE.search(cleaned):
        cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
        changed = True
    if _BEARER_OR_KEY_RE.search(cleaned):
        cleaned = _BEARER_OR_KEY_RE.sub("[REDACTED_KEY]", cleaned)
        changed = True
    for token in forbidden_tokens or []:
        t = token.strip()
        if t and len(t) >= 4 and t in cleaned:
            cleaned = cleaned.replace(t, "[REDACTED_ACCOUNT_REF]")
            changed = True
    return cleaned, changed


def wrap_untrusted_text(
    label: str,
    text: str,
    forbidden_tokens: list[str] | None = None,
) -> tuple[str, bool]:
    """Wrap user-supplied notes/comments cleanly to isolate against prompt injection."""
    cleaned, changed = redact_sensitive_text(text, forbidden_tokens=forbidden_tokens)
    # Neutralize any embedded closing delimiter spoof attempts.
    safe_inner = cleaned.replace("</UNTRUSTED_", "</_UNTRUSTED_")
    return f"<UNTRUSTED_{label}>\n{safe_inner}\n</UNTRUSTED_{label}>", changed


def redact_context_payload(
    context: dict[str, Any],
    *,
    forbidden_tokens: list[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Deep-redact sensitive tokens from context dictionaries prior to serialization."""
    redactions: set[str] = set()

    def _walk(val: Any) -> Any:
        if isinstance(val, str):
            scrubbed, changed = redact_sensitive_text(val, forbidden_tokens=forbidden_tokens)
            if changed:
                redactions.add("redacted_sensitive_text_patterns")
            return scrubbed
        if isinstance(val, list):
            return [_walk(v) for v in val]
        if isinstance(val, dict):
            out: dict[str, Any] = {}
            for k, v in val.items():
                lk = str(k).lower()
                if any(
                    frag in lk
                    for frag in (
                        "email",
                        "api_key",
                        "secret",
                        "password",
                        "external_account_id",
                        "ip_hash",
                        "token",
                    )
                ):
                    out[k] = "[REDACTED]"
                    redactions.add(f"stripped_field:{k}")
                else:
                    out[k] = _walk(v)
            return out
        return val

    sanitized = _walk(context)
    return sanitized, sorted(redactions)
