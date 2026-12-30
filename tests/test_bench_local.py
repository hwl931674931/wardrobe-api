"""Unit tests for app.bench_local offline CPU pipeline benchmark."""
from __future__ import annotations

from app.bench_local import run_local_benchmarks


def test_run_local_benchmarks_produces_valid_timings():
    rows = run_local_benchmarks(iterations=3)
    assert len(rows) == 5
    names = {r["name"] for r in rows}
    assert "compute_dhash(256px)" in names
    assert "alpha_matte(256px)" in names
    assert "rank_outfit_candidates(15)" in names
    for row in rows:
        assert row["avg_ms"] >= 0.0
        assert row["p95_ms"] >= row["avg_ms"] or row["p95_ms"] >= 0.0
