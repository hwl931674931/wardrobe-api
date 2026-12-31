"""Tests for multi-channel AI provider SLA scoreboard and GET /health/providers."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main
from app.provider_sla import evaluate_provider_sla


def test_evaluate_provider_sla_grades_healthy_and_degraded_channels() -> None:
    report = {
        "arcai:cutout": {"ok": 99, "fail": 1, "total": 100, "success_rate": 0.99, "avg_ms": 2100.0},
        "openai:vision": {"ok": 7, "fail": 3, "total": 10, "success_rate": 0.70, "avg_ms": 9500.0},
    }
    res = evaluate_provider_sla(report, min_success_rate_pct=95.0, max_avg_ms=8000.0)
    assert res["healthy"] is False
    assert res["status"] == "degraded"
    assert res["channels"]["arcai:cutout"]["sla_grade"] == "A"
    assert res["channels"]["arcai:cutout"]["status"] == "healthy"
    assert res["channels"]["openai:vision"]["sla_grade"] == "F"
    assert res["channels"]["openai:vision"]["status"] == "degraded"
    assert res["degraded_channels"] == ["openai:vision"]
    assert res["recommendations"]


def test_evaluate_provider_sla_empty_is_healthy() -> None:
    res = evaluate_provider_sla({})
    assert res["healthy"] is True
    assert res["tracked_channels"] == 0
    assert res["overall_success_rate_pct"] == 100.0


def test_health_providers_endpoint_enforces_metrics_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "prov-secret-token")
    client = TestClient(main.app)

    assert client.get("/health/providers").status_code == 401
    ok = client.get("/health/providers", headers={"Authorization": "Bearer prov-secret-token"})
    assert ok.status_code == 200
    body = ok.json()
    assert "overall_success_rate_pct" in body
    assert "channels" in body
