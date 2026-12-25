"""Unit tests for app.providers.base data contracts."""
from __future__ import annotations

from app.providers.base import ProviderError, TransparentResult


def test_provider_error_exposes_code_message_and_http_status():
    err = ProviderError("UPSTREAM_TIMEOUT", "upstream timed out", 504)
    assert err.code == "UPSTREAM_TIMEOUT"
    assert err.message == "upstream timed out"
    assert err.status == 504
    assert str(err) == "upstream timed out"


def test_transparent_result_default_meta_isolation():
    r1 = TransparentResult(png_bytes=b"\x89PNG")
    r2 = TransparentResult(png_bytes=b"\x89PNG")
    r1.meta["source"] = "test"
    assert r2.meta == {}
