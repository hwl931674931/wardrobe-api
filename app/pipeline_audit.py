"""Garment processing pipeline stage-funnel, stall detector, and failure-code inspector."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import sqlite3
import time
from typing import Any

KNOWN_STAGES = ("precheck", "generate", "describe", "done", "failed")


def evaluate_pipeline_funnel(
    rows: Iterable[Mapping[str, Any]],
    *,
    now_ts: float | None = None,
    stale_stage_sec: float = 1800.0,
    max_failure_rate_pct: float = 20.0,
) -> dict[str, Any]:
    """Summarize pipeline stage distribution, completion rate, stalled jobs, and error codes."""
    now = time.time() if now_ts is None else float(now_ts)
    stale_limit = max(60.0, float(stale_stage_sec))

    stages = {stage: 0 for stage in KNOWN_STAGES}
    other_stage = 0
    stalled_count = 0
    error_codes: dict[str, int] = {}
    total = 0

    for row in rows:
        if not isinstance(row, Mapping):
            continue
        total += 1
        stage = str(row.get("stage") or "").strip().lower()
        if stage in stages:
            stages[stage] += 1
        else:
            other_stage += 1

        updated_at = float(row.get("updated_at") or 0.0)
        if stage in ("precheck", "generate", "describe") and updated_at > 0:
            if (now - updated_at) >= stale_limit:
                stalled_count += 1

        err = str(row.get("error_code") or "").strip()
        if err:
            error_codes[err] = error_codes.get(err, 0) + 1

    terminal = stages["done"] + stages["failed"]
    completion_rate_pct = round((stages["done"] / terminal) * 100.0, 1) if terminal > 0 else 100.0
    failure_rate_pct = round((stages["failed"] / terminal) * 100.0, 1) if terminal > 0 else 0.0

    top_errors = [
        {"code": code, "count": count}
        for code, count in sorted(error_codes.items(), key=lambda pair: (-pair[1], pair[0]))[:5]
    ]

    recommendations: list[str] = []
    if stalled_count > 0:
        status = "stalled"
        recommendations.append(
            "Non-terminal pipelines exceeded stale_stage_sec; check worker logs and /health/queue."
        )
    elif terminal >= 5 and failure_rate_pct > max_failure_rate_pct:
        status = "elevated_failures"
        recommendations.append(
            "Pipeline failure rate exceeds threshold; inspect top_error_codes and upstream provider health."
        )
    else:
        status = "healthy"

    return {
        "status": status,
        "healthy": status == "healthy",
        "total_pipelines": total,
        "stages": {**stages, "other": other_stage},
        "in_progress": stages["precheck"] + stages["generate"] + stages["describe"],
        "stalled_count": stalled_count,
        "completion_rate_pct": completion_rate_pct,
        "failure_rate_pct": failure_rate_pct,
        "top_error_codes": top_errors,
        "recommendations": recommendations,
    }


def inspect_pipeline_funnel(
    db_path: str,
    *,
    now_ts: float | None = None,
    stale_stage_sec: float = 1800.0,
) -> dict[str, Any]:
    """Read SQLite pipeline table rows safely and evaluate funnel conversion metrics."""
    rows: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            fetched = conn.execute(
                "SELECT stage, error_code, updated_at FROM pipeline ORDER BY updated_at DESC LIMIT 5000"
            ).fetchall()
            rows = [dict(r) for r in fetched]
        finally:
            conn.close()
    except sqlite3.Error:
        rows = []
    return evaluate_pipeline_funnel(
        rows,
        now_ts=now_ts,
        stale_stage_sec=stale_stage_sec,
    )
