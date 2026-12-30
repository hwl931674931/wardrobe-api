"""Unit tests for app.cache_headers ETag computation and If-None-Match matching."""
from __future__ import annotations

from app.cache_headers import compute_etag, etag_matches


def test_compute_etag_is_deterministic_and_quoted():
    tag1 = compute_etag(b"transparent-png-bytes")
    tag2 = compute_etag(b"transparent-png-bytes")
    tag3 = compute_etag(b"different-png-bytes")

    assert tag1 == tag2
    assert tag1 != tag3
    assert tag1.startswith('"') and tag1.endswith('"')


def test_etag_matches_handles_exact_weak_list_and_wildcard():
    tag = compute_etag(b"sample")
    assert etag_matches(tag, tag) is True
    assert etag_matches(f"W/{tag}", tag) is True
    assert etag_matches(f'"other", {tag}', tag) is True
    assert etag_matches("*", tag) is True
    assert etag_matches('"mismatch"', tag) is False
    assert etag_matches(None, tag) is False
