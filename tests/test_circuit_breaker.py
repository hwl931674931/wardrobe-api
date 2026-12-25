"""Unit tests for ChannelCircuitBreaker and fast-failover in app.vision."""
from __future__ import annotations

import asyncio
import io

from PIL import Image

from app import config, vision
from app.circuit_breaker import ChannelCircuitBreaker
from app.providers.base import BaseProvider, ProviderError


def _jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (180, 180, 180)).save(buf, format="JPEG")
    return buf.getvalue()


def test_circuit_breaker_transitions_closed_open_half_open_closed():
    now = [100.0]
    cb = ChannelCircuitBreaker(failure_threshold=2, cooldown_seconds=30.0, clock=lambda: now[0])

    assert cb.state("openai") == "closed"
    assert cb.allow_request("openai") is True

    assert cb.record_failure("openai") == "closed"
    assert cb.record_failure("openai") == "open"
    assert cb.allow_request("openai") is False

    now[0] += 31.0
    assert cb.state("openai") == "half_open"
    assert cb.allow_request("openai") is True

    cb.record_success("openai")
    assert cb.state("openai") == "closed"


def test_vision_skips_open_primary_channel_immediately(monkeypatch):
    class _StubProvider(BaseProvider):
        def __init__(self):
            self.calls: list[str] = []

        async def generate_transparent(self, image_bytes: bytes, meta: dict):
            raise NotImplementedError

        async def analyze_cloth(self, image_ref: str, channel=None):
            name = (channel or {}).get("name", "unknown")
            self.calls.append(name)
            return {"safety_check": {"allow": True}, "cloth": {"category": "tops"}}

    channels = (
        {"name": "openai", "api_key": "k1", "model": "m1", "base_url": "https://api.example.com/v1"},
        {"name": "gemini", "api_key": "k2", "model": "m2", "base_url": "https://api.example.com/v1"},
    )
    monkeypatch.setattr(config, "VISION_CHANNELS", channels)
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    vision.vision_circuit_breaker.reset()
    try:
        for _ in range(3):
            vision.vision_circuit_breaker.record_failure("openai")
        provider = _StubProvider()
        res, used = asyncio.run(vision.analyze_with_fallback(_jpeg_bytes(), provider))
        assert used == "gemini"
        assert provider.calls == ["gemini"]
        assert res["cloth"]["category"] == "tops"
    finally:
        vision.vision_circuit_breaker.reset()
