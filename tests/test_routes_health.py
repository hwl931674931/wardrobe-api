"""Integration tests for /health and /health/ready response codes and non-secret output."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_health_liveness_returns_ok_without_config_leaks():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_health_ready_returns_503_when_signing_secret_missing(monkeypatch):
    client = TestClient(app)
    monkeypatch.setenv("RELAY_SIGNING_SECRET", "")
    resp = client.get("/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["ready"] is False
    assert body["checks"]["relay_signing_secret"] is False
