"""OWASP API security headers and early Content-Length DoS guard helpers."""
from __future__ import annotations

from fastapi.responses import Response

from . import config

# Extra multipart form overhead headroom above MAX_UPLOAD_BYTES
MULTIPART_OVERHEAD_BYTES = 1024 * 1024


def apply_security_headers(response: Response, request_id: str) -> None:
    """Attach hardened OWASP API security response headers."""
    response.headers.setdefault("X-Request-ID", request_id)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    if getattr(config, "ENABLE_HSTS", False):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


def content_length_exceeds_limit(content_length_header: str | None) -> bool:
    """Fast-fail oversized request bodies before FastAPI parses multipart streams."""
    raw = str(content_length_header or "").strip()
    if not raw:
        return False
    try:
        declared = int(raw)
    except ValueError:
        return False
    limit = int(getattr(config, "MAX_UPLOAD_BYTES", 8 * 1024 * 1024)) + MULTIPART_OVERHEAD_BYTES
    return declared > limit
