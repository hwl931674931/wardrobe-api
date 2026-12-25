"""Unit tests for app.env_doctor CLI exit codes and posture warnings."""
from __future__ import annotations

from app.env_doctor import run_env_doctor


def test_env_doctor_emits_hardening_warnings_and_posture(tmp_path):
    report = run_env_doctor(
        {
            "PROVIDER": "arcai",
            "ARCAI_BASE_URL": "https://api.example.com/v1",
            "ARCAI_IMAGE_API_KEY": "k1",
            "ARCAI_VISION_MODEL": "m1",
            "RELAY_SIGNING_SECRET": "s" * 32,
            "TASK_SIGNING_SECRET": "t" * 32,
            "DATA_DIR": str(tmp_path),
            "ENABLE_DOCS": "true",
            "ALLOW_DIRECT_FILE_UPLOAD": "true",
            "ALLOWED_IMAGE_HOSTS": "",
        }
    )
    assert report["ok"] is True
    assert len(report["warnings"]) == 3
    assert report["posture"]["docs_enabled"] is True
    assert report["posture"]["allowed_image_host_count"] == 0
