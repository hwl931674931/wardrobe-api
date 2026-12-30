"""Strict magic-byte sniffing and MIME validation for downloaded or uploaded images."""
from __future__ import annotations

ALLOWED_IMAGE_MIMES = frozenset({
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "application/octet-stream",
})

BLOCKED_MIMES = frozenset({
    "text/html",
    "text/xml",
    "application/xhtml+xml",
    "image/svg+xml",
    "application/javascript",
    "text/javascript",
    "application/pdf",
})


def detect_image_magic(head: bytes) -> str | None:
    """Inspect leading file magic bytes and return canonical format ('PNG' | 'JPEG' | 'WEBP') or None."""
    if not head or len(head) < 12:
        return None
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if head[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "WEBP"
    return None


def is_safe_image_mime(content_type: str | None) -> bool:
    """Reject explicitly dangerous content types (HTML/SVG/JS/PDF) while tolerating generic binary streams."""
    raw = str(content_type or "").split(";")[0].strip().lower()
    if not raw:
        return True
    if raw in BLOCKED_MIMES:
        return False
    return raw in ALLOWED_IMAGE_MIMES or raw.startswith("image/")
