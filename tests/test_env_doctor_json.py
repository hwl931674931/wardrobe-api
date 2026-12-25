"""Unit tests for `python -m app.env_doctor --json` CLI output."""
from __future__ import annotations

import json

from app import env_doctor


def test_env_doctor_json_flag_prints_valid_json(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("PROVIDER", "arcai")
    monkeypatch.setenv("ARCAI_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("ARCAI_IMAGE_API_KEY", "test-key")
    monkeypatch.setenv("ARCAI_VISION_MODEL", "vision-m")
    monkeypatch.setenv("RELAY_SIGNING_SECRET", "s" * 32)
    monkeypatch.setenv("TASK_SIGNING_SECRET", "t" * 32)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    rc = env_doctor.main(["--json"])
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert rc == 0
    assert parsed["ok"] is True
    assert "checks" in parsed and "posture" in parsed
