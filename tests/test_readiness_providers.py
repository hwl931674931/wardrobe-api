"""Unit tests for app.readiness across all three supported providers."""
from __future__ import annotations

from app.readiness import evaluate_readiness


def test_readiness_passes_for_all_three_providers(tmp_path):
    common = {
        "RELAY_SIGNING_SECRET": "x" * 32,
        "TASK_SIGNING_SECRET": "y" * 32,
        "DATA_DIR": str(tmp_path),
    }

    arcai = evaluate_readiness(
        {
            **common,
            "PROVIDER": "arcai",
            "ARCAI_BASE_URL": "https://api.example.com/v1",
            "ARCAI_IMAGE_API_KEY": "k1",
            "ARCAI_VISION_MODEL": "m1",
        }
    )
    assert arcai["ready"] is True

    compat = evaluate_readiness(
        {
            **common,
            "PROVIDER": "openai_compat",
            "OPENAI_COMPAT_BASE_URL": "https://api.example.com/v1",
            "OPENAI_COMPAT_API_KEY": "k2",
            "OPENAI_COMPAT_IMAGE_MODEL": "m-img",
            "OPENAI_COMPAT_VISION_MODEL": "m-vis",
        }
    )
    assert compat["ready"] is True

    aliyun = evaluate_readiness(
        {
            **common,
            "PROVIDER": "aliyun_dashscope",
            "ALIYUN_IMAGE_BASE_URL": "https://api.example.com/v1/image",
            "ALIYUN_TASK_BASE_URL": "https://api.example.com/v1/tasks",
            "ALIYUN_API_KEY": "k3",
            "ALIYUN_IMAGE_MODEL": "wanx-test",
        }
    )
    assert aliyun["ready"] is True
