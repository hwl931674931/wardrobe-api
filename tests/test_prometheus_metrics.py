"""Unit tests for Prometheus text exposition, latency histograms, and /health/metrics negotiation."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main
from app.metrics import MetricsRegistry, metrics


def test_metrics_registry_histograms_quantiles_and_prometheus_format():
    reg = MetricsRegistry()
    reg.inc("http_requests_total", 3)
    reg.inc("vision_fallback_total", 1)
    for ms in (8.0, 45.0, 220.0, 1200.0):
        reg.observe_ms("http_request_ms", ms)

    snap = reg.snapshot()
    assert snap["counters"]["http_requests_total"] == 3
    lat = snap["latencies"]["http_request_ms"]
    assert lat["count"] == 4
    assert lat["p50_ms"] > 0
    assert lat["p95_ms"] >= lat["p50_ms"]
    assert lat["p99_ms"] >= lat["p95_ms"]

    prom = reg.render_prometheus()
    assert "# TYPE wardrobe_api_http_requests_total counter" in prom
    assert "wardrobe_api_http_requests_total 3" in prom
    assert "# TYPE wardrobe_api_http_request_ms histogram" in prom
    assert 'wardrobe_api_http_request_ms_bucket{le="10"} 1' in prom
    assert 'wardrobe_api_http_request_ms_bucket{le="50"} 2' in prom
    assert 'wardrobe_api_http_request_ms_bucket{le="+Inf"} 4' in prom
    assert "wardrobe_api_http_request_ms_count 4" in prom


def test_health_metrics_endpoint_supports_prometheus_query_and_accept_header(monkeypatch):
    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    metrics.reset()
    client = TestClient(main.app)

    client.get("/health")
    prom_res = client.get("/health/metrics?format=prometheus")
    assert prom_res.status_code == 200
    assert prom_res.headers["content-type"].startswith("text/plain")
    assert "wardrobe_api_http_requests_total" in prom_res.text
    assert "wardrobe_api_http_request_ms_bucket" in prom_res.text

    accept_res = client.get("/health/metrics", headers={"Accept": "text/plain"})
    assert accept_res.status_code == 200
    assert "wardrobe_api_http_requests_total" in accept_res.text

    json_res = client.get("/health/metrics")
    assert json_res.status_code == 200
    body = json_res.json()
    assert "counters" in body and "latencies" in body
    assert "p95_ms" in body["latencies"]["http_request_ms"]
