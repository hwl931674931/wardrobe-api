"""Thread-safe in-memory operational counters, histograms, and Prometheus exposition."""
from __future__ import annotations

from collections import Counter
import re
from threading import Lock
from typing import Any

DEFAULT_LATENCY_BUCKETS_MS: tuple[float, ...] = (
    10.0,
    25.0,
    50.0,
    100.0,
    250.0,
    500.0,
    1000.0,
    2500.0,
    5000.0,
    10000.0,
)

_PROM_NAME_RE = re.compile(r"[^a-zA-Z0-9_]")


def _prom_metric_name(raw: str) -> str:
    cleaned = _PROM_NAME_RE.sub("_", str(raw or "").strip()).strip("_")
    if not cleaned:
        cleaned = "unnamed"
    if not cleaned.startswith("wardrobe_api_"):
        cleaned = f"wardrobe_api_{cleaned}"
    return cleaned


def _estimate_quantile_ms(
    bucket_counts: list[int],
    buckets: tuple[float, ...],
    total: int,
    quantile: float,
) -> float:
    if total <= 0:
        return 0.0
    rank = max(0.0, min(1.0, quantile)) * total
    prev_bound = 0.0
    prev_count = 0
    for idx, bound in enumerate(buckets):
        cum = bucket_counts[idx]
        if cum >= rank:
            span = max(1, cum - prev_count)
            fraction = max(0.0, min(1.0, (rank - prev_count) / span))
            return round(prev_bound + fraction * (bound - prev_bound), 2)
        prev_bound = bound
        prev_count = cum
    return round(buckets[-1], 2)


class MetricsRegistry:
    """Lightweight counter, latency histogram, and Prometheus text exposition registry."""

    def __init__(self, buckets_ms: tuple[float, ...] = DEFAULT_LATENCY_BUCKETS_MS) -> None:
        self._lock = Lock()
        self._buckets = tuple(sorted(float(b) for b in buckets_ms))
        self._counters: Counter[str] = Counter()
        self._latency_sum_ms: dict[str, float] = {}
        self._latency_count: Counter[str] = Counter()
        # Cumulative counts for each finite bucket boundary
        self._latency_buckets: dict[str, list[int]] = {}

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
            counts = self._latency_buckets.get(name)
            if counts is None:
                counts = [0] * len(self._buckets)
                self._latency_buckets[name] = counts
            for idx, bound in enumerate(self._buckets):
                if value <= bound:
                    counts[idx] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters = dict(self._counters)
            latencies: dict[str, Any] = {}
            for key, count in self._latency_count.items():
                if count <= 0:
                    continue
                bucket_counts = self._latency_buckets.get(key) or [0] * len(self._buckets)
                latencies[key] = {
                    "count": count,
                    "avg_ms": round(self._latency_sum_ms[key] / count, 2),
                    "p50_ms": _estimate_quantile_ms(bucket_counts, self._buckets, count, 0.50),
                    "p95_ms": _estimate_quantile_ms(bucket_counts, self._buckets, count, 0.95),
                    "p99_ms": _estimate_quantile_ms(bucket_counts, self._buckets, count, 0.99),
                }
        return {"counters": counters, "latencies": latencies}

    def render_prometheus(self) -> str:
        """Render counters and histograms in Prometheus text exposition format (v0.0.4)."""
        lines: list[str] = []
        with self._lock:
            for key in sorted(self._counters.keys()):
                metric = _prom_metric_name(key)
                lines.append(f"# HELP {metric} Counter for {key}")
                lines.append(f"# TYPE {metric} counter")
                lines.append(f"{metric} {self._counters[key]}")

            for key in sorted(self._latency_count.keys()):
                total = self._latency_count[key]
                if total <= 0:
                    continue
                metric = _prom_metric_name(key)
                lines.append(f"# HELP {metric} Latency histogram in milliseconds for {key}")
                lines.append(f"# TYPE {metric} histogram")
                bucket_counts = self._latency_buckets.get(key) or [0] * len(self._buckets)
                for idx, bound in enumerate(self._buckets):
                    le = int(bound) if bound.is_integer() else bound
                    lines.append(f'{metric}_bucket{{le="{le}"}} {bucket_counts[idx]}')
                lines.append(f'{metric}_bucket{{le="+Inf"}} {total}')
                lines.append(f"{metric}_sum {round(self._latency_sum_ms[key], 3)}")
                lines.append(f"{metric}_count {total}")

        return "\n".join(lines) + ("\n" if lines else "")

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._latency_sum_ms.clear()
            self._latency_count.clear()
            self._latency_buckets.clear()


metrics = MetricsRegistry()
