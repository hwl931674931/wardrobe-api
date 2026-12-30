"""Unit tests for app.key_rotation zero-downtime key rotation helper."""
from __future__ import annotations

from app.key_rotation import audit_rotation_readiness, generate_hex_secret, plan_key_rotation

_STRONG_A = "9f3a8c1e7b2d5046a1c8e3f90b4d6285a7e1c9d3f50284b6e8a0c2d4f613579b"
_STRONG_B = "4c8e2a6f0b9d3157e4a2c8f0b6d19375f2a4c6e8013579bd2468ace013579bdf"


def test_generate_hex_secret_produces_high_entropy_64_hex():
    s1 = generate_hex_secret(32)
    s2 = generate_hex_secret(32)
    assert len(s1) == 64
    assert s1 != s2


def test_audit_rotation_readiness_detects_steady_active_and_duplicate_states():
    steady = audit_rotation_readiness({"RELAY_SIGNING_SECRET": _STRONG_A, "MAX_TOKEN_TTL": "600"})
    assert steady["stage"] == "steady"
    assert steady["warnings"] == []

    active = audit_rotation_readiness(
        {"RELAY_SIGNING_SECRET": _STRONG_A, "RELAY_SIGNING_SECRET_PREVIOUS": _STRONG_B}
    )
    assert active["stage"] == "rotation_in_progress"
    assert active["warnings"] == []

    dup = audit_rotation_readiness(
        {"RELAY_SIGNING_SECRET": _STRONG_A, "RELAY_SIGNING_SECRET_PREVIOUS": _STRONG_A}
    )
    assert any("equals" in w for w in dup["warnings"])


def test_plan_key_rotation_includes_drain_window_and_never_leaks_old_secret():
    plan = plan_key_rotation({"RELAY_SIGNING_SECRET": _STRONG_A, "MAX_TOKEN_TTL": "900"})
    assert plan["current_stage"] == "steady"
    assert plan["drain_seconds"] == 900
    assert len(plan["new_secret"]) == 64
    assert len(plan["steps"]) == 5
    assert _STRONG_A[:12] not in str(plan)
