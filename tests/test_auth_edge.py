"""Edge-case tests for app.auth token verification and user-hash signing."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from app import auth, config


def _make_token(payload: dict, secret: str) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).rstrip(b"=").decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def test_verify_relay_token_rejects_expired_and_wrong_item(monkeypatch):
    secret = "test-relay-secret-32-chars-minimum!!"
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET", secret)
    monkeypatch.setattr(config, "MAX_TOKEN_TTL", 600)

    user_hash = "a" * 64
    expired = _make_token({"user_hash": user_hash, "item_id": "item-1", "exp": time.time() - 10, "nonce": "n1"}, secret)
    assert auth.verify_relay_token(expired, user_hash, "item-1") is None

    wrong_item = _make_token({"user_hash": user_hash, "item_id": "item-1", "exp": time.time() + 60, "nonce": "n2"}, secret)
    assert auth.verify_relay_token(wrong_item, user_hash, "item-2") is None

    too_long = _make_token({"user_hash": user_hash, "item_id": "item-1", "exp": time.time() + 3600, "nonce": "n3"}, secret)
    assert auth.verify_relay_token(too_long, user_hash, "item-1") is None
