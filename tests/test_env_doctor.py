"""Unit tests for app.env_doctor pre-flight diagnostics."""
from __future__ import annotations

import tempfile

from app.env_doctor import run_env_doctor


def test_env_doctor_reports_hardening_warnings_and_passes_ready_config():
    with tempfile.TemporaryDirectory() as tmp:
        report = run_env_doctor(
            {
                "RELAY_SIGNING_SECRET": "r" * 32,
                "TASK_SIGNING_SECRET": "t" * 32,
                "ARCAI_BASE_URL": "https://api.example.com/v1",
                "ARCAI_IMAGE_API_KEY": "stub-key",
                "DATA_DIR": tmp,
                "ENABLE_DOCS": "true",
                "ALLOWED_IMAGE_HOSTS": "",
            }
        )
        assert report["ok"] is True
        assert len(report["warnings"]) == 2
        assert "rrrr" not in str(report)


def test_env_doctor_clean_production_env_has_zero_warnings():
    with tempfile.TemporaryDirectory() as tmp:
        report = run_env_doctor(
            {
                "RELAY_SIGNING_SECRET": "r" * 32,
                "TASK_SIGNING_SECRET": "t" * 32,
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
