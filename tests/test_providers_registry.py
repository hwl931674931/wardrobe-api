"""Unit tests for app.providers.registry."""
from __future__ import annotations

import pytest

from app.providers.aliyun_dashscope import AliyunDashScopeProvider
from app.providers.arcai import ArcAIProvider
from app.providers.openai_compat import OpenAICompatProvider
from app.providers.registry import PROVIDERS, get_provider


def test_registry_contains_all_three_built_in_providers(monkeypatch):
    monkeypatch.setenv("OPENAI_COMPAT_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "test-placeholder-key")
    monkeypatch.setenv("OPENAI_COMPAT_IMAGE_MODEL", "img-model")
    monkeypatch.setenv("OPENAI_COMPAT_VISION_MODEL", "vis-model")
    monkeypatch.setenv("ALIYUN_IMAGE_BASE_URL", "https://api.example.com/v1/image")
    monkeypatch.setenv("ALIYUN_TASK_BASE_URL", "https://api.example.com/v1/tasks")
    monkeypatch.setenv("ALIYUN_API_KEY", "test-placeholder-key")
    monkeypatch.setenv("ALIYUN_IMAGE_MODEL", "wanx-test")

    assert set(PROVIDERS.keys()) == {"arcai", "openai_compat", "aliyun_dashscope"}
    assert isinstance(get_provider("arcai"), ArcAIProvider)
    assert isinstance(get_provider("openai_compat"), OpenAICompatProvider)
    assert isinstance(get_provider("aliyun_dashscope"), AliyunDashScopeProvider)


def test_registry_rejects_unknown_provider():
    with pytest.raises(ValueError):
        get_provider("nonexistent_provider")
