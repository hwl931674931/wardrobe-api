"""Unit tests for app.rate_policy structured rate and quota decisions."""
from __future__ import annotations

from app.rate_policy import evaluate_rate_decision


def test_evaluate_rate_decision_enforces_window_and_daily_limits():
    ok = evaluate_rate_decision(window_used=3, window_limit=20, daily_used=10, daily_limit=100)
    assert ok.allowed is True
    assert ok.code == "OK"
    assert ok.remaining == 17

    rl = evaluate_rate_decision(window_used=20, window_limit=20, daily_used=10, daily_limit=100, window_sec=60)
    assert rl.allowed is False
    assert rl.code == "RATE_LIMITED"
    assert rl.retry_after_sec == 60

    dq = evaluate_rate_decision(window_used=1, window_limit=20, daily_used=100, daily_limit=100, seconds_until_midnight=7200)
    assert dq.allowed is False
    assert dq.code == "DAILY_QUOTA"
    assert dq.retry_after_sec == 7200
