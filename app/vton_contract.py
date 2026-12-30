"""Pluggable Virtual Try-On (VTON) extension contract separating AGPL core from commercial adapters."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import time
from typing import Any, Protocol
from urllib.parse import urlparse

ALLOWED_GARMENT_TYPES = frozenset({"upper_body", "lower_body", "dress", "outerwear"})
ALLOWED_OUTPUT_FORMATS = frozenset({"png", "webp", "jpeg"})


@dataclass(frozen=True)
class VtonRequest:
    user_hash: str
    garment_id: str
    garment_image_url: str
    person_image_url: str
    garment_type: str = "upper_body"
    output_format: str = "png"
    user_consent_verified: bool = False


@dataclass(frozen=True)
class VtonResult:
    provider: str
    image_bytes: bytes
    content_type: str
    watermark_meta: dict[str, Any] = field(default_factory=dict)


class TryOnProvider(Protocol):
    name: str

    async def synthesize(self, req: VtonRequest) -> VtonResult: ...


def _is_https_url(raw: str) -> bool:
    parsed = urlparse(str(raw or "").strip())
    return parsed.scheme == "https" and bool(parsed.hostname)


def validate_vton_request(req: VtonRequest) -> list[str]:
    """Validate consent, HTTPS URLs, garment category, and format before invoking any VTON engine."""
    errors: list[str] = []
    if not req.user_consent_verified:
        errors.append("USER_CONSENT_REQUIRED")
    if len(str(req.user_hash or "").strip()) < 16:
        errors.append("INVALID_USER_HASH")
    if not str(req.garment_id or "").strip() or ".." in str(req.garment_id):
        errors.append("INVALID_GARMENT_ID")
    if not _is_https_url(req.garment_image_url):
        errors.append("INVALID_GARMENT_URL")
    if not _is_https_url(req.person_image_url):
        errors.append("INVALID_PERSON_URL")
    if req.garment_type not in ALLOWED_GARMENT_TYPES:
        errors.append("UNSUPPORTED_GARMENT_TYPE")
    if req.output_format not in ALLOWED_OUTPUT_FORMATS:
        errors.append("UNSUPPORTED_OUTPUT_FORMAT")
    return errors


def build_watermark_metadata(
    *,
    user_hash: str,
    garment_id: str,
    provider_name: str,
    generated_at: int | None = None,
) -> dict[str, Any]:
    """Build non-PII AI-generated content provenance metadata for try-on outputs."""
    ts = int(time.time()) if generated_at is None else int(generated_at)
    digest = hashlib.sha256(f"{user_hash}:{garment_id}:{provider_name}:{ts}".encode("utf-8")).hexdigest()[:16]
    return {
        "ai_generated": True,
        "content_label": "AI 虚拟试穿合成图",
        "provider": str(provider_name or "unknown").strip(),
        "trace_id": digest,
        "generated_at": ts,
    }


class VtonRegistry:
    """In-memory plugin registry for optional commercial VTON providers."""

    def __init__(self) -> None:
        self._providers: dict[str, TryOnProvider] = {}

    def register(self, provider: TryOnProvider) -> None:
        name = str(getattr(provider, "name", "") or "").strip().lower()
        if not name:
            raise ValueError("VTON_PROVIDER_NAME_REQUIRED")
        self._providers[name] = provider

    def get(self, name: str) -> TryOnProvider:
        key = str(name or "").strip().lower()
        if key not in self._providers:
            raise KeyError(f"VTON_PROVIDER_NOT_FOUND:{key}")
        return self._providers[key]

    def list_names(self) -> list[str]:
        return sorted(self._providers.keys())
