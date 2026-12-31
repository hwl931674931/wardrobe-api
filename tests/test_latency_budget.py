"""Tests for per-stage latency budget evaluator and GET /health/latency-budget."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main
from app.latency_budget import evaluate_latency_budgets


def test_evaluate_latency_budgets_detects_breach_and_tail_spike() -> None:
    snapshot = {
        "latencies": {
            "http_request_ms": {
                "count": 20,
                "avg_ms": 120.0,
                "p50_ms": 40.0,
                "p95_ms": 300.0,
                "p99_ms": 320.0,
            },
            "vision_analyze_ms": {
                "count": 10,
                "avg_ms": 4500.0,
                "p50_ms": 1000.0,
                "p95_ms": 7200.0,
                "p99_ms": 8000.0,
            },
        }
    }
    report = evaluate_latency_budgets(snapshot, tail_spike_ratio=5.0)
    assert report["healthy"] is False
    assert report["status"] == "degraded"
    assert report["breached_stages"] == ["vision_analyze_ms"]
    assert set(report["tail_spike_stages"]) == {"http_request_ms", "vision_analyze_ms"}
    assert len(report["recommendations"]) == 2


def test_evaluate_latency_budgets_healthy_empty_and_within_targets() -> None:
    empty = evaluate_latency_budgets({"latencies": {}})
    assert empty["healthy"] is True
    assert empty["tracked_stages"] == 0

    ok = evaluate_latency_budgets(
        {
            "latencies": {
                "http_request_ms": {
                    "count": 50,
                    "avg_ms": 85.0,
                    "p50_ms": 70.0,
                    "p95_ms": 180.0,
                    "p99_ms": 220.0,
                }
            }
        }
    )
    assert ok["healthy"] is True
    assert ok["breached_stages"] == []
    assert ok["tail_spike_stages"] == []


def test_health_latency_budget_endpoint_enforces_metrics_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "lat-secret-token")
    client = TestClient(main.app)

    assert client.get("/health/latency-budget").status_code == 401
    resp = client.get(
        "/health/latency-budget",
        headers={"Authorization": "Bearer lat-secret-token"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "healthy" in body
    assert "stages" in body
