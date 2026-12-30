"""Per-provider operational call tracking and health breakdown helpers."""
from __future__ import annotations

from threading import Lock
from typing import Any

from .metrics import metrics


class ProviderMetricsTracker:
    """Tracks per-provider success/failure counts and average latency alongside global metrics."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._stats: dict[str, dict[str, float]] = {}

    def record(self, provider: str, operation: str, *, ok: bool, elapsed_ms: float) -> None:
        key = f"{str(provider or 'unknown').strip().lower()}:{str(operation or 'call').strip().lower()}"
        safe_ms = max(0.0, float(elapsed_ms))
        with self._lock:
            entry = self._stats.setdefault(key, {"ok": 0.0, "fail": 0.0, "ms_sum": 0.0})
            if ok:
                entry["ok"] += 1.0
            else:
                entry["fail"] += 1.0
            entry["ms_sum"] += safe_ms

        metric_base = key.replace(":", "_")
        metrics.inc(f"provider_{metric_base}_{'ok' if ok else 'fail'}")
        metrics.observe_ms(f"provider_{metric_base}_ms", safe_ms)

    def report(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        with self._lock:
            for key, entry in sorted(self._stats.items()):
                ok_n = int(entry["ok"])
                fail_n = int(entry["fail"])
                total = ok_n + fail_n
                out[key] = {
                    "ok": ok_n,
                    "fail": fail_n,
                    "total": total,
                    "success_rate": round(ok_n / total, 4) if total > 0 else 1.0,
                    "avg_ms": round(entry["ms_sum"] / total, 2) if total > 0 else 0.0,
                }
        return out

    def reset(self) -> None:
        with self._lock:
            self._stats.clear()


provider_metrics = ProviderMetricsTracker()
