"""Unit & HTTP tests for app.cluster_health and GET /health/cluster."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import cluster_health, main
from app.circuit_breaker import vision_circuit_breaker


def test_collect_cluster_health_single_worker_ok():
    report = cluster_health.collect_cluster_health()
    assert report["status"] == "ok"
    assert report["mode"] == "single-worker-sqlite"
    assert report["redis"]["enabled"] is False
    assert report["vision_breakers"]["openai"] == "closed"
    assert report["uptime_seconds"] >= 0.0


def test_http_health_cluster_degrades_when_all_breakers_open():
    client = TestClient(main.app)
    ok_resp = client.get("/health/cluster")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["status"] == "ok"

    for ch in ("openai", "gemini"):
        for _ in range(5):
            vision_circuit_breaker.record_failure(ch)
    bad_resp = client.get("/health/cluster")
    assert bad_resp.status_code == 503
    assert bad_resp.json()["status"] == "degraded"
