"""Unit tests for app.request_id."""
from __future__ import annotations

from app.request_id import sanitize_or_create_request_id


def test_request_id_preserves_safe_and_replaces_unsafe_values():
    assert sanitize_or_create_request_id("trace_2026-12-25.01") == "trace_2026-12-25.01"
    generated = sanitize_or_create_request_id("bad\r\nheader")
    assert generated.startswith("req_")
    assert len(generated) == 28
    assert sanitize_or_create_request_id(None).startswith("req_")
