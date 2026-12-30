"""Production SLO & error-budget evaluator over in-memory HTTP metrics snapshots."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def evaluate_service_slo(
    snapshot: Mapping[str, Any],
    *,
    max_5xx_rate_pct: float = 1.0,
    max_p95_ms: float = 1500.0,
) -> dict[str, Any]:
    """Evaluate availability and latency SLO compliance plus remaining error budget."""
    raw_counters = snapshot.get("counters")
    counters: Mapping[str, Any] = raw_counters if isinstance(raw_counters, Mapping) else {}
    raw_latencies = snapshot.get("latencies")
    latencies: Mapping[str, Any] = raw_latencies if isinstance(raw_latencies, Mapping) else {}

    total_req = max(0, int(counters.get("http_requests_total") or 0))
    err_5xx = sum(
        max(0, int(val or 0))
        for key, val in counters.items()
        if str(key).startswith("http_status_5")
    )
    err_rate_pct = round((err_5xx / total_req) * 100.0, 3) if total_req > 0 else 0.0

    http_lat = latencies.get("http_request_ms")
    p95_ms = float(http_lat.get("p95_ms", 0.0)) if isinstance(http_lat, Mapping) else 0.0

    avail_ok = err_rate_pct <= max_5xx_rate_pct
    latency_ok = p95_ms <= max_p95_ms
    slo_met = avail_ok and latency_ok

    if max_5xx_rate_pct > 0:
        consumed_ratio = min(1.0, err_rate_pct / max_5xx_rate_pct)
        error_budget_remaining_pct = round((1.0 - consumed_ratio) * 100.0, 1)
    else:
        error_budget_remaining_pct = 100.0 if err_5xx == 0 else 0.0

    return {
        "slo_met": slo_met,
        "total_requests": total_req,
        "server_errors_5xx": err_5xx,
        "error_rate_5xx_pct": err_rate_pct,
        "p95_latency_ms": round(p95_ms, 2),
        "error_budget_remaining_pct": error_budget_remaining_pct,
        "targets": {
            "max_5xx_rate_pct": max_5xx_rate_pct,
            "max_p95_ms": max_p95_ms,
        },
        "checks": {
            "availability": avail_ok,
            "latency_p95": latency_ok,
        },
    }
