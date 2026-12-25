"""Unit tests for app.validation pure input validators."""
from __future__ import annotations

from app.validation import (
    is_valid_attempt_id,
    is_valid_https_origin,
    is_valid_item_id,
    is_valid_task_key,
    is_valid_user_hash,
)


def test_identifier_validators():
    assert is_valid_task_key("a" * 64) is True
    assert is_valid_task_key("a" * 63) is False
    assert is_valid_task_key("G" * 64) is False

    assert is_valid_item_id("item_01:abc-2.x") is True
    assert is_valid_item_id("../escape") is False
    assert is_valid_item_id("") is False

    assert is_valid_attempt_id("0123456789abcdef" * 2) is True
    assert is_valid_attempt_id("short") is False

    assert is_valid_user_hash("f" * 64) is True
    assert is_valid_user_hash("not-a-hash") is False


def test_https_origin_validator():
    assert is_valid_https_origin("https://api.example.com") is True
    assert is_valid_https_origin("https://api.example.com/") is True
    assert is_valid_https_origin("http://api.example.com") is False
    assert is_valid_https_origin("https://api.example.com/v1") is False
    assert is_valid_https_origin("https://api.example.com?a=1") is False
