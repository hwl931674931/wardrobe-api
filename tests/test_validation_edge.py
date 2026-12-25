"""Boundary tests for app.validation identifier and origin helpers."""
from __future__ import annotations

from app.validation import (
    is_valid_attempt_id,
    is_valid_https_origin,
    is_valid_item_id,
    is_valid_task_key,
    is_valid_user_hash,
)


def test_validation_boundary_lengths_and_origins():
    assert is_valid_task_key("0" * 64) is True
    assert is_valid_task_key("0" * 63) is False
    assert is_valid_task_key("A" * 64) is False

    assert is_valid_attempt_id("f" * 32) is True
    assert is_valid_attempt_id("f" * 31) is False

    assert is_valid_user_hash("a" * 64) is True
    assert is_valid_user_hash("g" * 64) is False

    assert is_valid_item_id("x" * 128) is True
    assert is_valid_item_id("x" * 129) is False

    assert is_valid_https_origin("https://api.example.com") is True
    assert is_valid_https_origin("https://api.example.com/") is True
    assert is_valid_https_origin("https://api.example.com/v1") is False
    assert is_valid_https_origin("http://api.example.com") is False
