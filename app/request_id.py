"""Safe X-Request-ID generation and sanitization helper."""
from __future__ import annotations

import re
import secrets

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def sanitize_or_create_request_id(incoming: str | None) -> str:
    raw = str(incoming or "").strip()
    if _SAFE_REQUEST_ID_RE.fullmatch(raw):
        return raw
    return f"req_{secrets.token_hex(12)}"
