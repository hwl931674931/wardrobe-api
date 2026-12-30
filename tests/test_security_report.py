"""Unit tests for app.security_report unified offline security compliance report."""
from __future__ import annotations

from app.main import app
from app.security_report import generate_security_report, render_markdown_report

_RELAY = "9f3a8c1e7b2d5046a1c8e3f90b4d6285a7e1c9d3f50284b6e8a0c2d4f613579b"
_TASK = "4c8e2a6f0b9d3157e4a2c8f0b6d19375f2a4c6e8013579bd2468ace013579bdf"


def test_generate_security_report_scores_clean_production_env_a_plus(tmp_path):
    report = generate_security_report(
        app,
        {
            "PROVIDER": "arcai",
            "ARCAI_BASE_URL": "https://api.example.com/v1",
            "ARCAI_IMAGE_API_KEY": "stub-image-key",
            "ARCAI_VISION_MODEL": "stub-vision-model",
            "RELAY_SIGNING_SECRET": _RELAY,
            "TASK_SIGNING_SECRET": _TASK,
            "DATA_DIR": str(tmp_path),
            "ENABLE_DOCS": "false",
            "ALLOW_DIRECT_FILE_UPLOAD": "false",
            "ALLOWED_IMAGE_HOSTS": ".tcb.qcloud.la",
        },
    )
    assert report["passed"] is True
    assert report["grade"] == "A+"
    assert report["openapi_auth_ok"] is True
    assert report["warning_count"] == 0

    md = render_markdown_report(report)
    assert "Grade A+" in md
    assert _RELAY[:10] not in md


def test_generate_security_report_flags_weak_secret_and_open_docs(tmp_path):
    report = generate_security_report(
        app,
        {
            "PROVIDER": "arcai",
            "ARCAI_BASE_URL": "https://api.example.com/v1",
            "ARCAI_IMAGE_API_KEY": "stub-image-key",
            "RELAY_SIGNING_SECRET": "changeme-weak",
            "TASK_SIGNING_SECRET": "changeme-weak",
            "DATA_DIR": str(tmp_path),
            "ENABLE_DOCS": "true",
            "ALLOWED_IMAGE_HOSTS": "",
        },
    )
    assert report["passed"] is False
    assert report["warning_count"] >= 3
    md = render_markdown_report(report)
    assert "## Warnings" in md
    assert "changeme-weak" not in md
