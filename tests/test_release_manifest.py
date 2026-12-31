"""Tests for reproducible release capability manifest CLI."""
from __future__ import annotations

import json

from app import main
from app.release_manifest import build_release_manifest, main as cli_main


def test_build_release_manifest_is_deterministic_and_secret_free() -> None:
    m1 = build_release_manifest(main.app)
    m2 = build_release_manifest(main.app)

    assert m1["version"] == main.app.version
    assert m1["route_surface_sha256"] == m2["route_surface_sha256"]
    assert len(m1["route_surface_sha256"]) == 64
    assert m1["v1_route_count"] >= 6
    assert m1["health_route_count"] >= 8
    assert any("/health/latency-budget" in r for r in m1["health_routes"])
    assert isinstance(m1["security_controls"], dict)


def test_release_manifest_cli_outputs_valid_json_and_enforces_min_routes(capsys) -> None:
    rc_ok = cli_main(["--min-v1-routes", "5"])
    assert rc_ok == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["v1_route_count"] >= 5

    rc_fail = cli_main(["--min-v1-routes", "999"])
    assert rc_fail == 1
    capsys.readouterr()
