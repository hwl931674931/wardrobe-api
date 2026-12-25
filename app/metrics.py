"""Thread-safe in-memory operational counters for wardrobe-api."""
from __future__ import annotations

from collections import Counter
from threading import Lock
from typing import Any


class MetricsRegistry:
    """Lightweight counter and latency summary registry without external dependencies."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: Counter[str] = Counter()
        self._latency_sum_ms: dict[str, float] = {}
        self._latency_count: Counter[str] = Counter()

    def inc(self, name: str, delta: int = 1) -> None:
        if delta <= 0:
            return
        with self._lock:
            self._counters[name] += delta

    def observe_ms(self, name: str, elapsed_ms: float) -> None:
        value = max(0.0, float(elapsed_ms))
        with self._lock:
            self._latency_sum_ms[name] = self._latency_sum_ms.get(name, 0.0) + value
            self._latency_count[name] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters = dict(self._counters)
            latencies = {
                k: {
                    "count": self._latency_count[k],
                    "avg_ms": round(self._latency_sum_ms[k] / self._latency_count[k], 2),
                }
                for k in self._latency_count
                if self._latency_count[k] > 0
            }
        return {"counters": counters, "latencies": latencies}

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._latency_sum_ms.clear()
            self._latency_count.clear()


metrics = MetricsRegistry()
