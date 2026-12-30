"""Unit tests for OWASP API security headers, early Content-Length 413 guard, and METRICS_TOKEN."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main


def test_owasp_security_headers_and_optional_hsts(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_HSTS", True)
    client = TestClient(main.app)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert res.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in res.headers["Content-Security-Policy"]
    assert res.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert res.headers["X-Permitted-Cross-Domain-Policies"] == "none"
    assert "max-age=31536000" in res.headers["Strict-Transport-Security"]


def test_middleware_rejects_oversized_content_length_with_413():
    client = TestClient(main.app)
    huge = str(config.MAX_UPLOAD_BYTES + 5 * 1024 * 1024)
    res = client.post("/v1/wardrobe/precheck", headers={"Content-Length": huge})
    assert res.status_code == 413
    assert res.json()["detail"]["code"] == "FILE_TOO_LARGE"


def test_metrics_endpoint_enforces_metrics_token_when_configured(monkeypatch):
    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "metrics-secret-9988776655443322")
    client = TestClient(main.app)

    unauth = client.get("/health/metrics")
    assert unauth.status_code == 401

    wrong = client.get("/health/metrics", headers={"Authorization": "Bearer wrong"})
    assert wrong.status_code == 401

    ok = client.get("/health/metrics", headers={"Authorization": "Bearer metrics-secret-9988776655443322"})
    assert ok.status_code == 200
