"""Integration tests for X-Request-ID, security headers, and opt-in /health/metrics."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main
from app.metrics import metrics


def test_security_headers_and_generated_request_id():
    metrics.reset()
    client = TestClient(main.app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"].startswith("req_")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"

    snap = metrics.snapshot()
    assert snap["counters"]["http_requests_total"] >= 1
    assert snap["counters"]["http_status_200"] >= 1
    assert snap["latencies"]["http_request_ms"]["count"] >= 1


def test_request_id_propagates_valid_and_replaces_unsafe_values():
    client = TestClient(main.app)
    resp_ok = client.get("/health", headers={"X-Request-ID": "trace-abc_123456"})
    assert resp_ok.headers["X-Request-ID"] == "trace-abc_123456"

    resp_bad = client.get("/health", headers={"X-Request-ID": "bad header value\r\n"})
    assert resp_bad.headers["X-Request-ID"].startswith("req_")


def test_health_metrics_disabled_by_default_and_enabled_when_opted_in(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(config, "METRICS_ENABLED", False)
    assert client.get("/health/metrics").status_code == 404

    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    resp = client.get("/health/metrics")
    assert resp.status_code == 200
    body = resp.json()
    assert "counters" in body and "latencies" in body
