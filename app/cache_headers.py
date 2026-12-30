"""HTTP ETag computation and If-None-Match negotiation helpers for immutable PNG downloads."""
from __future__ import annotations

import hashlib


def compute_etag(payload: bytes) -> str:
    """Return a quoted strong SHA-256 ETag (first 24 hex chars) for binary response payloads."""
    digest = hashlib.sha256(payload).hexdigest()[:24]
    return f'"{digest}"'


def etag_matches(if_none_match: str | None, current_etag: str) -> bool:
    """Check RFC-9110 If-None-Match header against the current ETag (supports weak tags and lists)."""
    raw = str(if_none_match or "").strip()
    if not raw or not current_etag:
        return False
    if raw == "*":
        return True
    normalized_current = current_etag.removeprefix("W/").strip()
    for part in raw.split(","):
        candidate = part.strip().removeprefix("W/").strip()
        if candidate == normalized_current:
            return True
    return False
