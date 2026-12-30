"""Unit & HTTP tests for app.cost_estimator and GET /health/cost-summary."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main
from app.cost_estimator import estimate_usage_cost


def test_estimate_usage_cost_calculates_spend_and_duplicate_savings():
    events = [
        {"action": "generate", "status": "succeeded"},
        {"action": "generate", "status": "succeeded"},
        {"action": "precheck", "status": "succeeded"},
        {"action": "describe", "status": "succeeded"},
        {"action": "ingest_check", "status": "advisory"},
        {"action": "resume", "status": "done"},
    ]
    report = estimate_usage_cost(events, image_gen_usd=0.05, vision_usd=0.005)
    assert report["counts"]["generate"] == 2
    assert report["counts"]["ingest_advisory"] == 1
    assert report["counts"]["resume_reused"] == 1
    assert report["estimated_spend_usd"]["image_gen"] == 0.1
    assert report["estimated_spend_usd"]["vision"] == 0.01
    assert report["estimated_spend_usd"]["total"] == 0.11
    assert report["avoided_generations"] == 2
    assert report["estimated_savings_usd"] == 0.1
    assert report["savings_pct"] > 45.0


def test_http_health_cost_summary_enforces_metrics_gate_and_token(monkeypatch):
    client = TestClient(main.app)

    monkeypatch.setattr(config, "METRICS_ENABLED", False)
    assert client.get("/health/cost-summary").status_code == 404

    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "cost-secret-token")
    assert client.get("/health/cost-summary").status_code == 401

    ok = client.get("/health/cost-summary", headers={"Authorization": "Bearer cost-secret-token"})
    assert ok.status_code == 200
    body = ok.json()
    assert "estimated_spend_usd" in body
    assert "estimated_savings_usd" in body
