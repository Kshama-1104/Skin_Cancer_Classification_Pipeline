"""Structured logging setup for the Core AI Platform API."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict


LOGGER_NAMESPACE = "skin_cancer_api"

_SENSITIVE_PATTERNS = (
    (re.compile(r"(postgresql(?:\+\w+)?://[^:\s/]+:)([^@\s/]+)(@)", re.IGNORECASE), r"\1[REDACTED]\3"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-~+/=]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9_-]{8,}\b"), "[REDACTED_API_KEY]"),
    (
        re.compile(
            r"((?:jwt_secret_key|api_key_pepper|aws_secret_access_key|aws_session_token|password|secret)\s*[=:]\s*['\"]?)([^\s,'\"\}]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
)


def redact_sensitive_text(text: str) -> str:
    """Scrub credentials, Bearer tokens, API keys, and DSN passwords from log strings."""
    cleaned = text
    for pattern, repl in _SENSITIVE_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


class SensitiveDataFilter(logging.Filter):
    """Logging filter that redacts sensitive credentials before formatting."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            rendered = redact_sensitive_text(record.getMessage())
            record.msg = rendered
            record.args = ()
        return True


class RedactingFormatter(logging.Formatter):
    """Plain-text formatter that redacts secrets from formatted exception tracebacks and stacks."""

    def formatException(self, ei: Any) -> str:
        return redact_sensitive_text(super().formatException(ei))

    def formatStack(self, stack_info: str) -> str:
        return redact_sensitive_text(super().formatStack(stack_info))


class StructuredJsonFormatter(logging.Formatter):
    """Render log records as single-line JSON without sensitive payload bytes."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": self.formatTime(record, datefmt="%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO", json_format: bool = False) -> logging.Logger:
    """Configure application logging idempotently."""
    logger = logging.getLogger(LOGGER_NAMESPACE)
    resolved_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(resolved_level)
    logger.handlers.clear()
    logger.propagate = False

    formatter: logging.Formatter
    if json_format:
        formatter = StructuredJsonFormatter()
    else:
        formatter = RedactingFormatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    handler = logging.StreamHandler()
    handler.setLevel(resolved_level)
    handler.setFormatter(formatter)
    handler.addFilter(SensitiveDataFilter())
    logger.addHandler(handler)
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a logger under the application namespace."""
    root = logging.getLogger(LOGGER_NAMESPACE)
    if not root.handlers:
        configure_logging()
    return logging.getLogger(f"{LOGGER_NAMESPACE}.{name}")
