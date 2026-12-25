"""Edge-case unit tests for app.quota_policy boundary handling."""
from __future__ import annotations

from app.quota_policy import compute_retry_after_seconds, evaluate_daily_quota


def test_quota_policy_handles_unlimited_and_boundary_values():
    unlimited = evaluate_daily_quota(used_today=999, daily_limit=0)
    assert unlimited["allowed"] is True
    assert unlimited["unlimited"] is True

    exact_limit = evaluate_daily_quota(used_today=10, daily_limit=10)
    assert exact_limit["allowed"] is False
    assert exact_limit["remaining"] == 0

    below = evaluate_daily_quota(used_today=9, daily_limit=10)
    assert below["allowed"] is True
    assert below["remaining"] == 1

    assert compute_retry_after_seconds(60.0, 59.8) == 1
    assert compute_retry_after_seconds(60.0, 10.2) == 50
