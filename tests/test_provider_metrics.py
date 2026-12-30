"""Unit tests for app.provider_metrics per-provider tracking."""
from __future__ import annotations

from app.metrics import metrics
from app.provider_metrics import ProviderMetricsTracker


def test_provider_metrics_tracker_computes_success_rate_and_avg_latency():
    metrics.reset()
    tracker = ProviderMetricsTracker()
    tracker.record("aliyun_dashscope", "generate", ok=True, elapsed_ms=1200.0)
    tracker.record("aliyun_dashscope", "generate", ok=True, elapsed_ms=1800.0)
    tracker.record("aliyun_dashscope", "generate", ok=False, elapsed_ms=3000.0)

    report = tracker.report()
    entry = report["aliyun_dashscope:generate"]
    assert entry["ok"] == 2
    assert entry["fail"] == 1
    assert entry["total"] == 3
    assert entry["success_rate"] == round(2 / 3, 4)
    assert entry["avg_ms"] == 2000.0

    snap = metrics.snapshot()
    assert snap["counters"]["provider_aliyun_dashscope_generate_ok"] == 2
    assert snap["counters"]["provider_aliyun_dashscope_generate_fail"] == 1
