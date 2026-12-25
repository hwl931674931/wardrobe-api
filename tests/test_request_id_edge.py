"""Boundary length and character-set tests for app.request_id."""
from __future__ import annotations

from app.request_id import sanitize_or_create_request_id


def test_request_id_boundaries_and_special_characters():
    # Exact min (8) and max (64) valid lengths
    min_ok = "a" * 8
    max_ok = "Z0._-" + ("b" * 59)
    assert sanitize_or_create_request_id(min_ok) == min_ok
    assert sanitize_or_create_request_id(max_ok) == max_ok

    # Too short (7) or too long (65) or unsafe chars -> regenerated
    assert sanitize_or_create_request_id("a" * 7).startswith("req_")
    assert sanitize_or_create_request_id("a" * 65).startswith("req_")
    assert sanitize_or_create_request_id("req/../../etc").startswith("req_")
    assert sanitize_or_create_request_id(None).startswith("req_")
