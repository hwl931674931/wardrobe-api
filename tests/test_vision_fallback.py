"""Unit tests for app.vision fallback chain and budget allocation."""
from __future__ import annotations

import asyncio
import io

import pytest
from PIL import Image

from app import config, vision
from app.providers.base import BaseProvider, ProviderError


def _sample_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 180, 160)).save(buf, format="JPEG")
    return buf.getvalue()


class _FakeProvider(BaseProvider):
    def __init__(self, responses: dict[str, object]):
        self.responses = responses
        self.calls: list[str] = []

    async def generate_transparent(self, image_bytes: bytes, mime: str, image_url: str = ""):
        raise NotImplementedError

    async def analyze_cloth(self, image_ref: str, channel: dict | None = None):
        name = (channel or {}).get("name", "unknown")
        self.calls.append(name)
        outcome = self.responses[name]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_is_fallbackable_classification():
    assert vision._is_fallbackable("UPSTREAM_503") is True
    assert vision._is_fallbackable("UPSTREAM_TIMEOUT") is True
    assert vision._is_fallbackable("UPSTREAM_429") is True
    assert vision._is_fallbackable("UPSTREAM_401") is True
    assert vision._is_fallbackable("UPSTREAM_PARSE") is True
    assert vision._is_fallbackable("UPSTREAM_400") is False
    assert vision._is_fallbackable("UPSTREAM_CONFIG") is False
    assert vision._is_fallbackable("") is False


def test_channel_budget_allocation(monkeypatch):
    monkeypatch.setattr(config, "VISION_PRIMARY_BUDGET_RATIO", 0.6)
    assert vision._channel_budget(0, 2, 100.0, True) == pytest.approx(60.0)
    assert vision._channel_budget(1, 2, 40.0, True) == pytest.approx(40.0)
    assert vision._channel_budget(0, 1, 100.0, True) == pytest.approx(100.0)
    assert vision._channel_budget(0, 2, 100.0, False) == pytest.approx(100.0)


def test_analyze_with_fallback_recovers_on_secondary_channel(monkeypatch):
    channels = (
        {"name": "openai", "api_key": "k1", "model": "m1", "base_url": "https://api.example.com/v1"},
        {"name": "gemini", "api_key": "k2", "model": "m2", "base_url": "https://api.example.com/v1"},
    )
    monkeypatch.setattr(config, "VISION_CHANNELS", channels)
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    provider = _FakeProvider(
        {
            "openai": ProviderError("UPSTREAM_503", "primary down", 503),
            "gemini": {"safety_check": {"allow": True}, "cloth": {"category": "tops"}},
        }
    )

    result, used_channel = asyncio.run(vision.analyze_with_fallback(_sample_jpeg_bytes(), provider))
    assert used_channel == "gemini"
    assert result["cloth"]["category"] == "tops"
    assert provider.calls == ["openai", "gemini"]


def test_analyze_with_fallback_does_not_fallback_on_safety_rejection_or_400(monkeypatch):
    channels = (
        {"name": "openai", "api_key": "k1", "model": "m1", "base_url": "https://api.example.com/v1"},
        {"name": "gemini", "api_key": "k2", "model": "m2", "base_url": "https://api.example.com/v1"},
    )
    monkeypatch.setattr(config, "VISION_CHANNELS", channels)
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    # Safety rejection is normal data -> must NEVER fall back
    safety_provider = _FakeProvider(
        {
            "openai": {"safety_check": {"allow": False, "reason": "blocked"}},
            "gemini": {"safety_check": {"allow": True}},
        }
    )
    res, ch = asyncio.run(vision.analyze_with_fallback(_sample_jpeg_bytes(), safety_provider))
    assert ch == "openai"
    assert res["safety_check"]["allow"] is False
    assert safety_provider.calls == ["openai"]

    # 400 error is non-fallbackable -> fails immediately
    bad_req_provider = _FakeProvider(
        {
            "openai": ProviderError("UPSTREAM_400", "bad input", 400),
            "gemini": {"safety_check": {"allow": True}},
        }
    )
    with pytest.raises(ProviderError) as exc_info:
        asyncio.run(vision.analyze_with_fallback(_sample_jpeg_bytes(), bad_req_provider))
    assert exc_info.value.code == "UPSTREAM_400"
    assert bad_req_provider.calls == ["openai"]


def test_analyze_with_fallback_requires_configured_channels(monkeypatch):
    monkeypatch.setattr(config, "VISION_CHANNELS", ())
    provider = _FakeProvider({})
    with pytest.raises(ProviderError) as exc_info:
        asyncio.run(vision.analyze_with_fallback(_sample_jpeg_bytes(), provider))
    assert exc_info.value.code == "UPSTREAM_CONFIG"
