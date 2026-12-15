"""Structured logging with secret redaction and PII-safe defaults."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterable
from typing import Any, TextIO

import structlog

_BOT_TOKEN_PATTERN = re.compile(r"(?:(?<=bot)|\b)\d{6,15}:[A-Za-z0-9_-]{20,}\b")
_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "token",
        "secret",
        "secret_token",
        "rest_token",
        "bot_token",
        "bearer_token",
        "webhook_secret_token",
        "incoming_webhook_token",
        "x-telegram-bot-api-secret-token",
    }
)


def redact_secrets(text: str, secrets: Iterable[str] = ()) -> str:
    """Mask known secrets and Telegram bot token patterns inside a string."""
    result = _BOT_TOKEN_PATTERN.sub("[REDACTED]", text)
    for secret in secrets:
        if secret and len(secret) >= 6:
            result = result.replace(secret, "[REDACTED]")
    return result


def _redact_value(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        return redact_secrets(value, secrets)
    if isinstance(value, dict):
        return {
            k: "[REDACTED]"
            if isinstance(k, str) and k.lower() in _SENSITIVE_KEYS
            else _redact_value(v, secrets)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item, secrets) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item, secrets) for item in value)
    return value


def _make_redaction_processor(secrets: tuple[str, ...]):
    def _processor(
        _logger: Any,
        _method_name: str,
        event_dict: dict[str, Any],
    ) -> dict[str, Any]:
        for key, value in list(event_dict.items()):
            if isinstance(key, str) and key.lower() in _SENSITIVE_KEYS:
                event_dict[key] = "[REDACTED]"
            else:
                event_dict[key] = _redact_value(value, secrets)
        return event_dict

    return _processor


class _RedactingFormatter(logging.Formatter):
    def __init__(self, secrets: tuple[str, ...]) -> None:
        super().__init__("%(message)s")
        self._secrets = secrets

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_secrets(formatted, self._secrets)


def configure_logging(
    *,
    level: str = "INFO",
    json_format: bool = True,
    secrets: Iterable[str] = (),
    stream: TextIO | None = None,
) -> None:
    """Configure stdlib logging + structlog with mandatory secret redaction."""
    secret_tuple = tuple(s for s in secrets if s)
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setLevel(numeric_level)
    handler.setFormatter(_RedactingFormatter(secret_tuple))

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(numeric_level)
    root.addHandler(handler)

    # Suppress verbose httpx/httpcore URL logging that contains Telegram bot tokens in paths
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    renderer: Any = (
        structlog.processors.JSONRenderer()
        if json_format
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _make_redaction_processor(secret_tuple),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str) -> Any:
    return structlog.get_logger(name)
