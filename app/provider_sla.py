"""Multi-channel upstream AI provider SLA grading and failover advisory evaluator."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _grade_provider(success_rate_pct: float, avg_ms: float, max_avg_ms: float) -> str:
    if success_rate_pct >= 99.0 and avg_ms <= max_avg_ms:
        return "A"
    if success_rate_pct >= 95.0 and avg_ms <= max_avg_ms * 1.5:
        return "B"
    if success_rate_pct >= 85.0:
        return "C"
    return "F"


def evaluate_provider_sla(
    provider_report: Mapping[str, Any],
    *,
    min_success_rate_pct: float = 95.0,
    max_avg_ms: float = 8000.0,
) -> dict[str, Any]:
    """Score per-provider call stats into SLA grades and emit failover recommendations."""
    min_sr = max(0.0, min(100.0, float(min_success_rate_pct)))
    lat_cap = max(50.0, float(max_avg_ms))

    channels: dict[str, dict[str, Any]] = {}
    degraded_channels: list[str] = []
    total_calls = 0
    total_ok = 0

    for key in sorted(provider_report.keys()):
        raw = provider_report[key]
        if not isinstance(raw, Mapping):
            continue
        ok_n = max(0, int(raw.get("ok") or 0))
        fail_n = max(0, int(raw.get("fail") or 0))
        total = max(ok_n + fail_n, int(raw.get("total") or 0))
        avg_ms = max(0.0, float(raw.get("avg_ms") or 0.0))

        sr_raw = raw.get("success_rate")
        if sr_raw is not None:
            sr_val = float(sr_raw)
            sr_pct = round(sr_val * 100.0, 2) if sr_val <= 1.0 else round(sr_val, 2)
        else:
            sr_pct = round((ok_n / total) * 100.0, 2) if total > 0 else 100.0

        total_calls += total
        total_ok += ok_n

        if total == 0:
            status = "idle"
            grade = "A"
        else:
            grade = _grade_provider(sr_pct, avg_ms, lat_cap)
            sla_ok = sr_pct >= min_sr and avg_ms <= lat_cap
            status = "healthy" if sla_ok else "degraded"
            if not sla_ok:
                degraded_channels.append(str(key))

        channels[str(key)] = {
            "ok": ok_n,
            "fail": fail_n,
            "total": total,
            "success_rate_pct": sr_pct,
            "avg_ms": round(avg_ms, 2),
            "sla_grade": grade,
            "status": status,
        }

    overall_sr = round((total_ok / total_calls) * 100.0, 2) if total_calls > 0 else 100.0
    healthy = len(degraded_channels) == 0

    recommendations: list[str] = []
    if degraded_channels:
        recommendations.append(
            f"Degraded AI provider channel(s): {', '.join(degraded_channels)}; verify fallback channel and circuit breaker state via /health/cluster."
        )

    return {
        "healthy": healthy,
        "status": "healthy" if healthy else "degraded",
        "tracked_channels": len(channels),
        "total_calls": total_calls,
        "overall_success_rate_pct": overall_sr,
        "degraded_channels": degraded_channels,
        "channels": channels,
        "recommendations": recommendations,
    }
