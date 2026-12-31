"""Per-stage latency budget evaluator and P99/P50 tail-amplification diagnostics."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

DEFAULT_P95_BUDGETS_MS: dict[str, float] = {
    "http_request_ms": 1500.0,
    "vision_analyze_ms": 6000.0,
    "transparent_generate_ms": 15000.0,
    "download_image_ms": 3000.0,
}


def evaluate_latency_budgets(
    snapshot: Mapping[str, Any],
    *,
    p95_budgets_ms: Mapping[str, float] | None = None,
    default_p95_budget_ms: float = 2000.0,
    tail_spike_ratio: float = 5.0,
) -> dict[str, Any]:
    """Compare observed latency histograms against P95 budgets and flag tail spikes."""
    budgets = dict(DEFAULT_P95_BUDGETS_MS)
    if p95_budgets_ms:
        for k, v in p95_budgets_ms.items():
            budgets[str(k)] = max(1.0, float(v))

    raw_lat = snapshot.get("latencies") if isinstance(snapshot, Mapping) else {}
    latencies: Mapping[str, Any] = raw_lat if isinstance(raw_lat, Mapping) else {}
    ratio_limit = max(1.5, float(tail_spike_ratio))

    stages: dict[str, dict[str, Any]] = {}
    breached_stages: list[str] = []
    tail_spike_stages: list[str] = []

    for name in sorted(latencies.keys()):
        entry = latencies[name]
        if not isinstance(entry, Mapping):
            continue
        count = max(0, int(entry.get("count") or 0))
        avg_ms = float(entry.get("avg_ms") or 0.0)
        p50_ms = float(entry.get("p50_ms") or 0.0)
        p95_ms = float(entry.get("p95_ms") or 0.0)
        p99_ms = float(entry.get("p99_ms") or 0.0)

        budget_ms = float(budgets.get(name, default_p95_budget_ms))
        within_budget = p95_ms <= budget_ms
        tail_ratio = round(p99_ms / max(1.0, p50_ms), 2) if p99_ms > 0 else 1.0
        tail_spike = count >= 5 and p99_ms > 50.0 and tail_ratio >= ratio_limit

        if not within_budget:
            breached_stages.append(name)
        if tail_spike:
            tail_spike_stages.append(name)

        stages[name] = {
            "count": count,
            "avg_ms": round(avg_ms, 2),
            "p50_ms": round(p50_ms, 2),
            "p95_ms": round(p95_ms, 2),
            "p99_ms": round(p99_ms, 2),
            "p95_budget_ms": round(budget_ms, 2),
            "within_budget": within_budget,
            "tail_ratio_p99_p50": tail_ratio,
            "tail_spike": tail_spike,
        }

    recommendations: list[str] = []
    if breached_stages:
        recommendations.append(
            f"P95 budget breached on: {', '.join(breached_stages)}; check upstream provider latency and concurrency limits."
        )
    if tail_spike_stages:
        recommendations.append(
            f"High P99/P50 tail amplification on: {', '.join(tail_spike_stages)}; inspect cold retries or SQLite WAL contention."
        )

    healthy = len(breached_stages) == 0
    return {
        "healthy": healthy,
        "status": "healthy" if healthy else "degraded",
        "tracked_stages": len(stages),
        "breached_stages": breached_stages,
        "tail_spike_stages": tail_spike_stages,
        "stages": stages,
        "recommendations": recommendations,
    }
