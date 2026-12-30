"""Task queue backlog, zombie-task detector, and recent failure-rate inspector."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import sqlite3
import time
from typing import Any


def summarize_queue_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    now_ts: float | None = None,
    stuck_threshold_sec: float = 360.0,
    recent_window_sec: float = 3600.0,
) -> dict[str, Any]:
    """Compute backlog counts, stuck processing tasks, and recent failure rate."""
    now = time.time() if now_ts is None else float(now_ts)
    stuck_sec = max(30.0, float(stuck_threshold_sec))
    recent_cutoff = now - max(60.0, float(recent_window_sec))

    counts = {"queued": 0, "processing": 0, "succeeded": 0, "failed": 0, "other": 0}
    stuck_processing = 0
    recent_total = 0
    recent_failed = 0

    for row in rows:
        if not isinstance(row, Mapping):
            continue
        status = str(row.get("status") or "").strip().lower()
        if status in counts:
            counts[status] += 1
        else:
            counts["other"] += 1

        created_at = float(row.get("created_at") or 0.0)
        started_at = float(row.get("started_at") or created_at)
        if status == "processing" and started_at > 0 and (now - started_at) >= stuck_sec:
            stuck_processing += 1
        if created_at >= recent_cutoff:
            recent_total += 1
            if status == "failed":
                recent_failed += 1

    recent_failure_rate = round((recent_failed / recent_total) * 100.0, 1) if recent_total > 0 else 0.0
    backlog = counts["queued"] + counts["processing"]
    healthy = stuck_processing == 0 and backlog < 50

    return {
        "healthy": healthy,
        "backlog": backlog,
        "counts": counts,
        "stuck_processing_count": stuck_processing,
        "recent_window_total": recent_total,
        "recent_failure_rate_pct": recent_failure_rate,
    }


def inspect_task_queue(
    db_path: str,
    *,
    now_ts: float | None = None,
    stuck_threshold_sec: float = 360.0,
) -> dict[str, Any]:
    """Inspect SQLite tasks table for queue backlog and zombie processing jobs."""
    rows: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            fetched = conn.execute(
                "SELECT status, created_at, started_at, finished_at FROM tasks ORDER BY created_at DESC LIMIT 2000"
            ).fetchall()
            rows = [dict(r) for r in fetched]
        finally:
            conn.close()
    except sqlite3.Error:
        rows = []
    return summarize_queue_rows(rows, now_ts=now_ts, stuck_threshold_sec=stuck_threshold_sec)
