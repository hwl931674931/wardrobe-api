"""Nonce replay table, task_tombstones, and attempt-idempotency health inspector."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import sqlite3
import time
from typing import Any


def evaluate_idempotency_health(
    nonces: Iterable[Mapping[str, Any]],
    tombstones: Iterable[Mapping[str, Any]],
    attempts: Iterable[Mapping[str, Any]],
    *,
    now_ts: float | None = None,
    expired_nonce_warn_threshold: int = 500,
    hotspot_attempt_threshold: int = 3,
) -> dict[str, Any]:
    """Summarize active/expired replay nonces, tombstone codes, and retry hotspots."""
    now = time.time() if now_ts is None else float(now_ts)
    warn_limit = max(1, int(expired_nonce_warn_threshold))
    retry_limit = max(2, int(hotspot_attempt_threshold))

    active_nonces = 0
    expired_nonces = 0
    for row in nonces:
        if not isinstance(row, Mapping):
            continue
        exp = float(row.get("exp") or 0.0)
        if exp > now:
            active_nonces += 1
        else:
            expired_nonces += 1

    tombstone_codes: dict[str, int] = {}
    total_tombstones = 0
    for row in tombstones:
        if not isinstance(row, Mapping):
            continue
        total_tombstones += 1
        code = str(row.get("error_code") or "UNKNOWN").strip() or "UNKNOWN"
        tombstone_codes[code] = tombstone_codes.get(code, 0) + 1

    attempts_by_task: dict[str, int] = {}
    total_attempts = 0
    for row in attempts:
        if not isinstance(row, Mapping):
            continue
        tk = str(row.get("task_key") or "").strip()
        if not tk:
            continue
        total_attempts += 1
        attempts_by_task[tk] = attempts_by_task.get(tk, 0) + 1

    hotspot_tasks = sum(1 for count in attempts_by_task.values() if count >= retry_limit)
    max_attempts = max(attempts_by_task.values()) if attempts_by_task else 0

    recommendations: list[str] = []
    if expired_nonces >= warn_limit:
        status = "needs_prune"
        recommendations.append(
            "Run `python -m app.storage_maintenance` to prune expired used_nonce entries."
        )
    elif hotspot_tasks > 0:
        status = "elevated_retries"
        recommendations.append(
            "Inspect /health/queue and upstream vision logs for repeated recreate attempts."
        )
    else:
        status = "healthy"

    return {
        "status": status,
        "healthy": status == "healthy",
        "nonces": {
            "active": active_nonces,
            "expired": expired_nonces,
            "total": active_nonces + expired_nonces,
        },
        "tombstones": {
            "total": total_tombstones,
            "by_error_code": tombstone_codes,
        },
        "attempts": {
            "total": total_attempts,
            "unique_tasks": len(attempts_by_task),
            "hotspot_tasks": hotspot_tasks,
            "max_attempts_per_task": max_attempts,
        },
        "recommendations": recommendations,
    }


def inspect_idempotency_store(
    db_path: str,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Read used_nonce, task_tombstones, and task_attempts rows from SQLite safely."""
    nonces: list[dict[str, Any]] = []
    tombstones: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            nonces = [
                dict(r)
                for r in conn.execute("SELECT exp FROM used_nonce LIMIT 10000").fetchall()
            ]
            tombstones = [
                dict(r)
                for r in conn.execute(
                    "SELECT error_code FROM task_tombstones LIMIT 5000"
                ).fetchall()
            ]
            attempts = [
                dict(r)
                for r in conn.execute("SELECT task_key FROM task_attempts LIMIT 10000").fetchall()
            ]
        finally:
            conn.close()
    except sqlite3.Error:
        pass

    return evaluate_idempotency_health(
        nonces,
        tombstones,
        attempts,
        now_ts=now_ts,
    )
