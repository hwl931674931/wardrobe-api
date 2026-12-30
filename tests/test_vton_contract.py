"""Unit tests for app.vton_contract commercial virtual try-on extension contract."""
from __future__ import annotations

import asyncio

import pytest

from app.vton_contract import (
    VtonRegistry,
    VtonRequest,
    VtonResult,
    build_watermark_metadata,
    validate_vton_request,
)


class _StubCommercialTryOn:
    name = "stub-vton"

    async def synthesize(self, req: VtonRequest) -> VtonResult:
        meta = build_watermark_metadata(
            user_hash=req.user_hash,
            garment_id=req.garment_id,
            provider_name=self.name,
            generated_at=1767000000,
        )
        return VtonResult(
            provider=self.name,
            image_bytes=b"\x89PNG\r\n\x1a\nstub",
            content_type="image/png",
            watermark_meta=meta,
        )


def test_validate_vton_request_enforces_consent_https_and_types():
    bad = VtonRequest(
        user_hash="short",
        garment_id="../bad",
        garment_image_url="http://insecure.example/g.png",
        person_image_url="file:///etc/passwd",
        garment_type="hat",
        output_format="gif",
        user_consent_verified=False,
    )
    errs = validate_vton_request(bad)
    assert "USER_CONSENT_REQUIRED" in errs
    assert "INVALID_USER_HASH" in errs
    assert "INVALID_GARMENT_ID" in errs
    assert "INVALID_GARMENT_URL" in errs
    assert "INVALID_PERSON_URL" in errs
    assert "UNSUPPORTED_GARMENT_TYPE" in errs
    assert "UNSUPPORTED_OUTPUT_FORMAT" in errs

    good = VtonRequest(
        user_hash="a" * 64,
        garment_id="item_001",
        garment_image_url="https://example.tcb.qcloud.la/g.png",
        person_image_url="https://example.tcb.qcloud.la/p.jpg",
        garment_type="upper_body",
        output_format="png",
        user_consent_verified=True,
    )
    assert validate_vton_request(good) == []


def test_vton_registry_and_watermark_metadata():
    reg = VtonRegistry()
    reg.register(_StubCommercialTryOn())
    assert reg.list_names() == ["stub-vton"]

    provider = reg.get("stub-vton")
    req = VtonRequest(
        user_hash="b" * 64,
        garment_id="g-42",
        garment_image_url="https://example.tcb.qcloud.la/g.png",
        person_image_url="https://example.tcb.qcloud.la/p.jpg",
        user_consent_verified=True,
    )
    res = asyncio.run(provider.synthesize(req))
    assert res.provider == "stub-vton"
    assert res.watermark_meta["ai_generated"] is True
    assert len(res.watermark_meta["trace_id"]) == 16

    with pytest.raises(KeyError, match="VTON_PROVIDER_NOT_FOUND"):
        reg.get("missing")
