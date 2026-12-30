"""Unit tests for app.secret_audit secret strength, key separation, and posture checks."""
from __future__ import annotations

from app.secret_audit import audit_secret_strength, audit_signing_posture, shannon_entropy_bits


def test_audit_secret_strength_flags_short_low_entropy_and_placeholders():
    assert shannon_entropy_bits("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa") < 1.0
    weak_warnings = audit_secret_strength("RELAY_SIGNING_SECRET", "replace-with-short")
    assert any("shorter" in w for w in weak_warnings)
    assert any("placeholder" in w for w in weak_warnings)

    strong = "9f4b8c2a7e1d6053a4c9f8b2e7d103568a2c4e6f9b1d35790a2c4e6f8b1d3579"
    assert audit_secret_strength("RELAY_SIGNING_SECRET", strong) == []


def test_audit_signing_posture_detects_key_reuse_wildcard_proxy_and_unauth_metrics():
    same = "9f4b8c2a7e1d6053a4c9f8b2e7d103568a2c4e6f9b1d35790a2c4e6f8b1d3579"
    warnings = audit_signing_posture(
        {
            "RELAY_SIGNING_SECRET": same,
            "TASK_SIGNING_SECRET": same,
            "RELAY_SIGNING_SECRET_PREVIOUS": "7c1e9a3b5d7f90123456789abcdef0123456789abcdef0123456789abcdef012",
            "METRICS_ENABLED": "true",
            "METRICS_TOKEN": "",
            "TRUSTED_PROXIES": "*",
        }
    )
    joined = "\n".join(warnings)
    assert "must not be identical" in joined
    assert "RELAY_SIGNING_SECRET_PREVIOUS" in joined
    assert "METRICS_TOKEN" in joined
    assert "TRUSTED_PROXIES" in joined
