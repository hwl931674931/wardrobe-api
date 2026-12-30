"""Unit tests for dual-key zero-downtime HMAC signing rotation and strict token validation."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from app import auth, config


def _make_token(secret: str, user_hash: str, item_id: str, *, nonce: str = "a" * 24, exp_offset: int = 120) -> str:
    payload = {
        "user_hash": user_hash,
        "item_id": item_id,
        "exp": int(time.time()) + exp_offset,
        "nonce": nonce,
    }
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).rstrip(b"=").decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def test_verify_relay_token_accepts_primary_and_previous_secret_during_rotation(monkeypatch):
    new_secret = "new-prod-secret-9f8e7d6c5b4a32109f8e7d6c5b4a"
    old_secret = "old-prod-secret-1029384756abcdef1029384756ab"
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET", new_secret)
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET_PREVIOUS", old_secret)

    u = "a" * 64
    t_new = _make_token(new_secret, u, "item-1")
    t_old = _make_token(old_secret, u, "item-1")
    t_bad = _make_token("wrong-secret-xxxxxxxxxxxxxxxxxxxxxxxx", u, "item-1")

    assert auth.verify_relay_token(t_new, u, "item-1") is not None
    assert auth.verify_relay_token(t_old, u, "item-1") is not None
    assert auth.verify_relay_token(t_bad, u, "item-1") is None


def test_verify_relay_token_rejects_non_ascii_and_non_hex_signature(monkeypatch):
    secret = "new-prod-secret-9f8e7d6c5b4a32109f8e7d6c5b4a"
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET", secret)
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET_PREVIOUS", "")

    u = "a" * 64
    valid = _make_token(secret, u, "item-1")
    payload_b64 = valid.split(".")[0]
    assert auth.verify_relay_token(f"{payload_b64}.{'z' * 64}", u, "item-1") is None
    assert auth.verify_relay_token(valid + "中", u, "item-1") is None
    assert auth.verify_relay_token(valid, u, "item-中文") is None
