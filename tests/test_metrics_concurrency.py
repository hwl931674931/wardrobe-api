"""Multi-threaded thread-safety tests for app.metrics.MetricsRegistry."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.metrics import MetricsRegistry


def test_metrics_registry_is_thread_safe_under_concurrent_increments():
    reg = MetricsRegistry()

    def worker():
        for _ in range(100):
            reg.inc("concurrent_hits")
            reg.observe_ms("latency_ms", 10.0)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(worker) for _ in range(8)]
        for f in futures:
            f.result()

    snap = reg.snapshot()
    assert snap["counters"]["concurrent_hits"] == 800
    assert snap["latencies"]["latency_ms"]["count"] == 800
    assert snap["latencies"]["latency_ms"]["avg_ms"] == 10.0
