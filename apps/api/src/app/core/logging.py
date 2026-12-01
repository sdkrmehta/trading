from __future__ import annotations

import logging
import re
from collections.abc import MutableMapping
from typing import Any

import structlog

from app.core.config import Settings

REDACTED = "[REDACTED]"

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "api_key",
    "api-key",
    "apikey",
    "x-goog-api-key",
    "gemini_api_key",
    "groq_api_key",
    "openrouter_api_key",
    "exn-api-key",
    "exn-sign",
    "authorization",
    "cookie",
    "private_key",
    "encryption_key",
    "mongodb_uri",
    "credential",
)

_SENSITIVE_VALUE_PATTERNS = (
    # MongoDB connection string credentials: mongodb(+srv)://user:pass@host
    re.compile(r"(mongodb(?:\+srv)?://[^:\s/]+:)([^@\s]+)(@)", re.IGNORECASE),
    # Bearer / Authorization header values
    re.compile(r"(Bearer\s+)([A-Za-z0-9\-._~+/]+=*)", re.IGNORECASE),
    # PEM private keys
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
)


def _scrub_string(value: str) -> str:
    cleaned = value
    cleaned = _SENSITIVE_VALUE_PATTERNS[0].sub(rf"\1{REDACTED}\3", cleaned)
    cleaned = _SENSITIVE_VALUE_PATTERNS[1].sub(rf"\1{REDACTED}", cleaned)
    cleaned = _SENSITIVE_VALUE_PATTERNS[2].sub(REDACTED, cleaned)
    return cleaned


def _scrub_value(key: str, value: Any) -> Any:
    lower_key = key.lower()
    if any(fragment in lower_key for fragment in _SENSITIVE_KEY_FRAGMENTS):
        return REDACTED
    if isinstance(value, dict):
        return {k: _scrub_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_value(key, item) for item in value]
    if isinstance(value, str):
        return _scrub_string(value)
    return value


def redact_secrets_processor(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Structlog processor ensuring sensitive keys and credential patterns are never logged."""
    return {k: _scrub_value(str(k), v) for k, v in event_dict.items()}


def configure_logging(settings: Settings) -> None:
    """Configure structured logging with secret redaction and request context merging."""
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_secrets_processor,
    ]

    renderer: structlog.types.Processor = (
        structlog.dev.ConsoleRenderer()
        if settings.effective_log_format == "console"
        else structlog.processors.JSONRenderer()
    )

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    root_logger.addHandler(handler)
    root_logger.setLevel(log_level)

    # Silence verbose third-party loggers unless elevated.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
