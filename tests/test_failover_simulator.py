"""Unit tests for app.failover_simulator vision circuit-breaker failover drill."""
from __future__ import annotations

from app.failover_simulator import run_failover_drill


def test_run_failover_drill_verifies_open_fallback_half_open_and_recovery():
    report = run_failover_drill(failure_threshold=3, cooldown_seconds=30.0)
    assert report["ok"] is True
    assert report["fallback_verified"] is True
    assert report["half_open_verified"] is True
    assert report["recovery_verified"] is True
    assert len(report["timeline"]) == 6
