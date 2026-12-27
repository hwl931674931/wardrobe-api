"""Structured JSON logging and ContextVar request-ID propagation (zero external dependencies)."""
from __future__ import annotations

import contextvars
from datetime import datetime, timezone
import json
import logging
from typing import Any

REQUEST_ID_CTX: contextvars.ContextVar[str] = contextvars.ContextVar("wardrobe_request_id", default="-")


def bind_request_id(request_id: str) -> contextvars.Token[str]:
    return REQUEST_ID_CTX.set(request_id or "-")


def unbind_request_id(token: contextvars.Token[str]) -> None:
    REQUEST_ID_CTX.reset(token)


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON enriched with request_id."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": REQUEST_ID_CTX.get("-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(log_format: str = "text", log_level: str = "INFO") -> None:
    """Configure root logging handlers with either structured JSON or concise text output."""
    level = getattr(logging, str(log_level or "INFO").upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)

    fmt_mode = str(log_format or "text").strip().lower()
    if fmt_mode == "json":
        formatter: logging.Formatter = JsonLogFormatter()
    else:
        formatter = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")

    if not root.handlers:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)
    else:
        for existing_handler in root.handlers:
            existing_handler.setFormatter(formatter)
