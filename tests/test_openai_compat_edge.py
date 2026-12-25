"""Edge-case tests for OpenAICompatProvider fail-fast configuration."""
from __future__ import annotations

import pytest

from app.providers.base import ProviderError
from app.providers.openai_compat import OpenAICompatProvider


def test_openai_compat_provider_rejects_missing_env_vars():
    with pytest.raises(ProviderError) as exc1:
        OpenAICompatProvider(env={})
    assert exc1.value.code == "UPSTREAM_CONFIG"

    with pytest.raises(ProviderError) as exc2:
        OpenAICompatProvider(
            env={
                "OPENAI_COMPAT_BASE_URL": "http://insecure.example.com/v1",
                "OPENAI_COMPAT_API_KEY": "test-key",
                "OPENAI_COMPAT_IMAGE_MODEL": "img-m",
                "OPENAI_COMPAT_VISION_MODEL": "vis-m",
            }
        )
    assert exc2.value.code == "UPSTREAM_CONFIG"
