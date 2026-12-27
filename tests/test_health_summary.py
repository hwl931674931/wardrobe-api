"""Unit tests for app.health_summary.build_posture_summary."""
from __future__ import annotations

from app.health_summary import build_posture_summary


def test_posture_summary_reports_flags_without_leaking_secrets():
    fake_env = {
        "PROVIDER": "openai_compat",
        "ENABLE_DOCS": "false",
        "METRICS_ENABLED": "true",
        "ALLOW_DIRECT_FILE_UPLOAD": "0",
        "ONE_TIME_DOWNLOAD": "yes",
        "ALLOWED_IMAGE_HOSTS": ".tcb.qcloud.la, .myqcloud.com",
        "RELAY_SIGNING_SECRET": "super-secret-value-never-returned",
        "OPENAI_COMPAT_API_KEY": "another-secret-never-returned",
    }
    summary = build_posture_summary(fake_env)
    assert summary == {
        "provider": "openai_compat",
        "docs_enabled": False,
        "metrics_enabled": True,
        "direct_upload_enabled": False,
        "one_time_download": True,
        "redis_enabled": False,
        "allowed_image_host_count": 2,
    }
    assert build_posture_summary({**fake_env, "REDIS_URL": "redis://127.0.0.1:6379/0"})["redis_enabled"] is True
    serialized = str(summary)
    assert "super-secret" not in serialized
    assert "another-secret" not in serialized
