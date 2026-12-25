"""Unit tests for app.config env helpers and safe defaults."""
from __future__ import annotations

from app import config


def test_get_bool_and_get_list_parsing(monkeypatch):
    monkeypatch.setenv("TEST_FLAG_TRUE", "yes")
    monkeypatch.setenv("TEST_FLAG_FALSE", "0")
    monkeypatch.setenv("TEST_HOST_LIST", " .tcb.qcloud.la , Example.COM. , ")

    assert config._get_bool("TEST_FLAG_TRUE", False) is True
    assert config._get_bool("TEST_FLAG_FALSE", True) is False
    assert config._get_bool("TEST_FLAG_MISSING", True) is True
    assert config._get_list("TEST_HOST_LIST") == (".tcb.qcloud.la", "example.com")
    assert config._get_list("TEST_HOST_LIST_MISSING") == ()


def test_safe_production_defaults():
    assert isinstance(config.ENABLE_DOCS, bool)
    assert isinstance(config.METRICS_ENABLED, bool)
    assert isinstance(config.ALLOW_DIRECT_FILE_UPLOAD, bool)
    assert config.MAX_REDIRECTS >= 1
    assert config.MAX_UPLOAD_BYTES >= 1024 * 1024
