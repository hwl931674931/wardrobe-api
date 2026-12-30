"""Unit tests for app.deploy_preflight production deployment gate CLI."""
from __future__ import annotations

from app.deploy_preflight import run_deploy_preflight
from app.main import app

_RELAY = "9f3a8c1e7b2d5046a1c8e3f90b4d6285a7e1c9d3f50284b6e8a0c2d4f613579b"
_TASK = "4c8e2a6f0b9d3157e4a2c8f0b6d19375f2a4c6e8013579bd2468ace013579bdf"


def test_run_deploy_preflight_ready_with_bench(tmp_path):
    report = run_deploy_preflight(
        app,
        {
            "PROVIDER": "arcai",
            "ARCAI_BASE_URL": "https://api.example.com/v1",
            "ARCAI_IMAGE_API_KEY": "stub-key",
            "ARCAI_VISION_MODEL": "stub-vision",
            "RELAY_SIGNING_SECRET": _RELAY,
            "TASK_SIGNING_SECRET": _TASK,
            "DATA_DIR": str(tmp_path),
            "ENABLE_DOCS": "false",
            "ALLOW_DIRECT_FILE_UPLOAD": "false",
            "ALLOWED_IMAGE_HOSTS": ".tcb.qcloud.la",
        },
        include_bench=True,
    )
    assert report["verdict"] == "READY"
    assert report["ready_to_deploy"] is True
    assert report["security_grade"] == "A+"
    assert report["warning_count"] == 0
    assert len(report["benchmarks"]) == 5


def test_run_deploy_preflight_blocks_incomplete_env(tmp_path):
    report = run_deploy_preflight(
        app,
        {
            "PROVIDER": "arcai",
            "ARCAI_BASE_URL": "http://insecure.example.com",
            "DATA_DIR": str(tmp_path),
        },
    )
    assert report["verdict"] == "BLOCKED"
    assert report["ready_to_deploy"] is False
