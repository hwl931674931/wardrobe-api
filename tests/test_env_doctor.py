"""Unit tests for app.env_doctor pre-flight diagnostics."""
from __future__ import annotations

import tempfile

from app.env_doctor import run_env_doctor


_RELAY_SECRET = "9f3a8c1e7b2d5046a1c8e3f90b4d6285a7e1c9d3f50284b6e8a0c2d4f613579b"
_TASK_SECRET = "4c8e2a6f0b9d3157e4a2c8f0b6d19375f2a4c6e8013579bd2468ace013579bdf"


def test_env_doctor_reports_hardening_warnings_and_passes_ready_config():
    with tempfile.TemporaryDirectory() as tmp:
        report = run_env_doctor(
            {
                "RELAY_SIGNING_SECRET": _RELAY_SECRET,
                "TASK_SIGNING_SECRET": _TASK_SECRET,
                "ARCAI_BASE_URL": "https://api.example.com/v1",
                "ARCAI_IMAGE_API_KEY": "stub-key",
                "DATA_DIR": tmp,
                "ENABLE_DOCS": "true",
                "ALLOWED_IMAGE_HOSTS": "",
            }
        )
        assert report["ok"] is True
        assert len(report["warnings"]) == 2
        assert _RELAY_SECRET[:8] not in str(report)


def test_env_doctor_clean_production_env_has_zero_warnings():
    with tempfile.TemporaryDirectory() as tmp:
        report = run_env_doctor(
            {
                "RELAY_SIGNING_SECRET": _RELAY_SECRET,
                "TASK_SIGNING_SECRET": _TASK_SECRET,
                "ARCAI_BASE_URL": "https://api.example.com/v1",
                "ARCAI_IMAGE_API_KEY": "stub-key",
                "DATA_DIR": tmp,
                "ENABLE_DOCS": "false",
                "ALLOW_DIRECT_FILE_UPLOAD": "false",
                "ALLOWED_IMAGE_HOSTS": ".tcb.qcloud.la",
            }
        )
        assert report["ok"] is True
        assert report["warnings"] == []
