"""Unit tests for app.quota_policy."""
from __future__ import annotations

from app.quota_policy import compute_retry_after_seconds, evaluate_daily_quota


def test_evaluate_daily_quota_handles_unlimited_and_capped():
    assert evaluate_daily_quota(50, 0)["unlimited"] is True
    assert evaluate_daily_quota(50, 0)["allowed"] is True

    under = evaluate_daily_quota(3, 10)
    assert under["allowed"] is True
    assert under["remaining"] == 7

    at_cap = evaluate_daily_quota(10, 10)
    assert at_cap["allowed"] is False
    assert at_cap["remaining"] == 0


def test_compute_retry_after_seconds_minimum_one():
    assert compute_retry_after_seconds(60, 12.2) == 48
    assert compute_retry_after_seconds(60, 65) == 1
