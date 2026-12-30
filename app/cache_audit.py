"""Task result-cache footprint, stale-blob bloat, and item-reuse efficiency auditor."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import json
import sqlite3
import time
from typing import Any


def _extract_source_fingerprint(meta_raw: Any) -> str:
    """Extract an optional source hash/fingerprint from task meta JSON without raising."""
    if isinstance(meta_raw, Mapping):
        for key in ("dhash", "source_hash", "image_hash"):
            val = str(meta_raw.get(key) or "").strip()
            if val:
                return val
        return ""
    if isinstance(meta_raw, str) and meta_raw.strip():
        try:
            parsed = json.loads(meta_raw)
        except (ValueError, TypeError):
            return ""
        if isinstance(parsed, Mapping):
            return _extract_source_fingerprint(parsed)
    return ""


def evaluate_cache_efficiency(
    rows: Iterable[Mapping[str, Any]],
    *,
    now_ts: float | None = None,
    download_ttl_sec: float = 3600.0,
    stale_failed_sec: float = 86400.0,
    max_blob_bytes: int = 128 * 1024 * 1024,
    expired_bloat_threshold: int = 20,
) -> dict[str, Any]:
    """Summarize task-cache blob footprint, reclaimable stale rows, and reuse signals."""
    now = time.time() if now_ts is None else float(now_ts)
    ttl_sec = max(60.0, float(download_ttl_sec))
    failed_ttl_sec = max(300.0, float(stale_failed_sec))
    blob_limit = max(1024, int(max_blob_bytes))
    bloat_count_limit = max(1, int(expired_bloat_threshold))

    total_tasks = 0
    succeeded_with_blob = 0
    total_blob_bytes = 0
    expired_blob_count = 0
    reclaimable_blob_bytes = 0
    stale_failed_count = 0

    seen_item_pairs: set[tuple[str, str]] = set()
    repeat_item_tasks = 0
    seen_fingerprints: set[str] = set()
    duplicate_fingerprints = 0

    for row in rows:
        if not isinstance(row, Mapping):
            continue
        total_tasks += 1
        status = str(row.get("status") or "").strip().lower()
        created_at = float(row.get("created_at") or 0.0)
        finished_at = float(row.get("finished_at") or created_at)
        blob_bytes = max(0, int(row.get("result_bytes") or 0))

        user_hash = str(row.get("user_hash") or "").strip()
        item_id = str(row.get("item_id") or "").strip()
        if user_hash and item_id:
            pair = (user_hash, item_id)
            if pair in seen_item_pairs:
                repeat_item_tasks += 1
            else:
                seen_item_pairs.add(pair)

        fp = _extract_source_fingerprint(row.get("meta"))
        if fp:
            if fp in seen_fingerprints:
                duplicate_fingerprints += 1
            else:
                seen_fingerprints.add(fp)

        if blob_bytes > 0:
            succeeded_with_blob += 1
            total_blob_bytes += blob_bytes
            if status == "succeeded" and finished_at > 0 and (now - finished_at) > ttl_sec:
                expired_blob_count += 1
                reclaimable_blob_bytes += blob_bytes

        if status == "failed" and created_at > 0 and (now - created_at) > failed_ttl_sec:
            stale_failed_count += 1

    avg_blob_bytes = int(total_blob_bytes / succeeded_with_blob) if succeeded_with_blob > 0 else 0
    reclaimable_ratio_pct = (
        round((reclaimable_blob_bytes / total_blob_bytes) * 100.0, 1)
        if total_blob_bytes > 0
        else 0.0
    )
    repeat_ratio_pct = (
        round((repeat_item_tasks / total_tasks) * 100.0, 1)
        if total_tasks > 0
        else 0.0
    )

    recommendations: list[str] = []
    if expired_blob_count >= bloat_count_limit or total_blob_bytes >= blob_limit:
        status_label = "bloated"
        recommendations.append(
            "Run storage_maintenance or tighten DOWNLOAD_TTL to reclaim expired PNG blobs."
        )
    elif stale_failed_count >= bloat_count_limit:
        status_label = "degraded"
        recommendations.append(
            "Prune stale failed tasks and inspect /health/queue for upstream failures."
        )
    else:
        status_label = "healthy"

    if duplicate_fingerprints > 0:
        recommendations.append(
            "Enable /v1/wardrobe/ingest-check before paid matting to skip duplicate source images."
        )

    return {
        "status": status_label,
        "healthy": status_label == "healthy",
        "total_tasks": total_tasks,
        "cached_blob_count": succeeded_with_blob,
        "total_blob_bytes": total_blob_bytes,
        "avg_blob_bytes": avg_blob_bytes,
        "expired_blob_count": expired_blob_count,
        "reclaimable_blob_bytes": reclaimable_blob_bytes,
        "reclaimable_ratio_pct": reclaimable_ratio_pct,
        "stale_failed_count": stale_failed_count,
        "repeat_item_tasks": repeat_item_tasks,
        "repeat_ratio_pct": repeat_ratio_pct,
        "duplicate_source_fingerprints": duplicate_fingerprints,
        "recommendations": recommendations,
    }


def inspect_task_cache(
    db_path: str,
    *,
    now_ts: float | None = None,
    download_ttl_sec: float = 3600.0,
) -> dict[str, Any]:
    """Read lightweight metadata & BLOB lengths from SQLite tasks table for cache auditing."""
    rows: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            fetched = conn.execute(
                "SELECT user_hash, item_id, status, created_at, finished_at, "
                "COALESCE(LENGTH(result_png), 0) AS result_bytes, meta "
                "FROM tasks ORDER BY created_at DESC LIMIT 2000"
            ).fetchall()
            rows = [dict(r) for r in fetched]
        finally:
            conn.close()
    except sqlite3.Error:
        rows = []
    return evaluate_cache_efficiency(
        rows,
        now_ts=now_ts,
        download_ttl_sec=download_ttl_sec,
    )
