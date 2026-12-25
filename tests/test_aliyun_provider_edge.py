"""Edge-case tests for AliyunDashScopeProvider fail-fast configuration."""
from __future__ import annotations

import pytest

from app.providers.aliyun_dashscope import AliyunDashScopeProvider
from app.providers.base import ProviderError


def test_aliyun_provider_rejects_missing_or_http_urls():
    with pytest.raises(ProviderError) as exc1:
        AliyunDashScopeProvider(env={"ALIYUN_IMAGE_BASE_URL": "http://api.example.com/v1"})
    assert exc1.value.code == "UPSTREAM_CONFIG"

    with pytest.raises(ProviderError) as exc2:
        AliyunDashScopeProvider(
            env={
                "ALIYUN_IMAGE_BASE_URL": "https://api.example.com/v1/image",
                "ALIYUN_TASK_BASE_URL": "https://api.example.com/v1/tasks",
                "ALIYUN_API_KEY": "",
                "ALIYUN_IMAGE_MODEL": "wanx-test",
            }
        )
    assert exc2.value.code == "UPSTREAM_CONFIG"
