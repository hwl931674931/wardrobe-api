"""Unit & HTTP tests for app.slo_evaluator and GET /health/slo."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main
from app.slo_evaluator import evaluate_service_slo


def test_evaluate_service_slo_computes_error_budget_and_breaches():
    healthy = evaluate_service_slo(
        {
            "counters": {"http_requests_total": 1000, "http_status_200": 995, "http_status_500": 2},
            "latencies": {"http_request_ms": {"p95_ms": 180.5}},
        }
    )
    assert healthy["slo_met"] is True
    assert healthy["error_rate_5xx_pct"] == 0.2
    assert healthy["error_budget_remaining_pct"] == 80.0

    breached = evaluate_service_slo(
        {
            "counters": {"http_requests_total": 100, "http_status_502": 5},
            "latencies": {"http_request_ms": {"p95_ms": 2200.0}},
        }
    )
    assert breached["slo_met"] is False
    assert breached["checks"]["availability"] is False
    assert breached["checks"]["latency_p95"] is False
    assert breached["error_budget_remaining_pct"] == 0.0


def test_http_health_slo_enforces_metrics_gate_and_token(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(config, "METRICS_ENABLED", False)
    assert client.get("/health/slo").status_code == 404

    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "slo-secret")
    assert client.get("/health/slo").status_code == 401

    ok = client.get("/health/slo", headers={"Authorization": "Bearer slo-secret"})
    assert ok.status_code == 200
    assert "error_budget_remaining_pct" in ok.json()
