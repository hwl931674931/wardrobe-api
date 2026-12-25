"""Focused unit tests for app.auth bearer extraction and deterministic task keys."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.auth import extract_bearer_token, sign_user_hash, task_key


def test_extract_bearer_token_validates_scheme():
    assert extract_bearer_token("Bearer abc.def") == "abc.def"
    assert extract_bearer_token("  bearer token-123  ") == "token-123"
    assert extract_bearer_token("raw-token") == "raw-token"
    assert extract_bearer_token(None) == ""


def test_task_key_is_deterministic_64_hex_and_user_scoped():
    h1 = sign_user_hash("user-a")
    h2 = sign_user_hash("user-b")
    k1 = task_key(h1, "item-1")
    k2 = task_key(h1, "item-1")
    k3 = task_key(h2, "item-1")
    assert len(k1) == 64
    assert k1 == k2
    assert k1 != k3
