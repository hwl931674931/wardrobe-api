"""Unit tests for thread-safe in-memory metrics registry."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.metrics import MetricsRegistry


def test_metrics_inc_observe_and_reset():
    reg = MetricsRegistry()
    reg.inc("tasks.submitted", 2)
    reg.inc("tasks.submitted", 3)
    reg.inc("tasks.ignored", 0)
    reg.observe_ms("vision.precheck", 120.5)
    reg.observe_ms("vision.precheck", 279.5)

    snap = reg.snapshot()
    assert snap["counters"]["tasks.submitted"] == 5
    assert "tasks.ignored" not in snap["counters"]
    assert snap["latencies"]["vision.precheck"]["count"] == 2
    assert snap["latencies"]["vision.precheck"]["avg_ms"] == 200.0

    reg.reset()
    assert reg.snapshot() == {"counters": {}, "latencies": {}}


def test_metrics_thread_safety_under_concurrency():
    reg = MetricsRegistry()

    def worker(_):
        for _ in range(50):
            reg.inc("concurrent.hits")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(8)))

    assert reg.snapshot()["counters"]["concurrent.hits"] == 400
