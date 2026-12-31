"""Tests for secret-redacted config snapshot exporter and drift-diff CLI."""
from __future__ import annotations

import json

from app.config_snapshot import (
    build_redacted_config_snapshot,
    diff_config_snapshots,
    main as cli_main,
)


def test_build_redacted_config_snapshot_masks_all_secrets_and_url_creds() -> None:
    fake_cfg = {
        "RELAY_SIGNING_SECRET": "super-secret-value-12345",
        "ARCAI_API_KEY": "",
        "METRICS_TOKEN": "tok-abcdef",
        "REDIS_URL": "redis://:myredispass@redis.internal:6379/0",
        "DAILY_QUOTA": 25,
        "METRICS_ENABLED": True,
    }
    snap = build_redacted_config_snapshot(fake_cfg)
    cfg = snap["config"]
    assert cfg["RELAY_SIGNING_SECRET"] == "<set:len=24>"
    assert cfg["ARCAI_API_KEY"] == "<unset>"
    assert cfg["METRICS_TOKEN"] == "<set:len=10>"
    assert cfg["REDIS_URL"] == "redis://<redacted>@redis.internal:6379/0"
    assert cfg["DAILY_QUOTA"] == 25
    assert cfg["METRICS_ENABLED"] is True

    dumped = json.dumps(snap)
    assert "super-secret-value-12345" not in dumped
    assert "tok-abcdef" not in dumped
    assert "myredispass" not in dumped


def test_diff_config_snapshots_and_cli_drift_exit_code(tmp_path, capsys) -> None:
    baseline = build_redacted_config_snapshot()
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")

    assert cli_main(["--diff", str(baseline_path)]) == 0
    same = json.loads(capsys.readouterr().out)
    assert same["in_sync"] is True
    assert same["drift_count"] == 0

    mutated = dict(baseline["config"])
    mutated["DAILY_QUOTA"] = 999
    mutated["NEW_FLAG"] = True
    diff = diff_config_snapshots(baseline, {"config": mutated})
    assert diff["in_sync"] is False
    assert "DAILY_QUOTA" in diff["changed"]
    assert "NEW_FLAG" in diff["added"]
