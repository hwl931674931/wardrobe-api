"""Tests for HMAC-SHA256 webhook signer and replay-protected verifier."""
from __future__ import annotations

import json

from app.webhook_signer import (
    EVENT_HEADER,
    SIGNATURE_HEADER,
    build_webhook_headers,
    main as cli_main,
    sign_webhook_payload,
    verify_webhook_signature,
)


def test_sign_and_verify_roundtrip() -> None:
    payload = '{"event":"task.succeeded","taskKey":"tk_123"}'
    secret = "whsec_primary_test_key_9f8e7d6c5b4a"
    ts = 1_700_000_000

    header = sign_webhook_payload(payload, secret, timestamp=ts)
    assert header.startswith(f"t={ts},v1=")

    result = verify_webhook_signature(payload, header, secret, now_ts=ts + 15)
    assert result["valid"] is True
    assert result["reason"] == "OK"
    assert result["matched_secret_index"] == 0


def test_verify_supports_rolling_previous_secret() -> None:
    payload = '{"event":"task.failed","taskKey":"tk_456"}'
    old_secret = "whsec_old_key_111111"
    new_secret = "whsec_new_key_222222"
    ts = 1_700_000_000

    header = sign_webhook_payload(payload, old_secret, timestamp=ts)
    result = verify_webhook_signature(
        payload,
        header,
        [new_secret, old_secret],
        now_ts=ts + 10,
    )
    assert result["valid"] is True
    assert result["matched_secret_index"] == 1


def test_verify_rejects_replay_and_tampering() -> None:
    payload = '{"event":"task.succeeded","taskKey":"tk_789"}'
    secret = "whsec_strict_key_abcdef"
    ts = 1_700_000_000
    header = sign_webhook_payload(payload, secret, timestamp=ts)

    # Expired beyond 300s tolerance
    expired = verify_webhook_signature(payload, header, secret, now_ts=ts + 601, tolerance_sec=300)
    assert expired["valid"] is False
    assert expired["reason"] == "TIMESTAMP_OUT_OF_TOLERANCE"

    # Tampered payload
    tampered = verify_webhook_signature(
        '{"event":"task.succeeded","taskKey":"tk_EVIL"}',
        header,
        secret,
        now_ts=ts + 5,
    )
    assert tampered["valid"] is False
    assert tampered["reason"] == "SIGNATURE_MISMATCH"


def test_build_headers_and_cli_roundtrip(capsys) -> None:
    payload = '{"ok":true}'
    secret = "whsec_cli_secret_xyz"
    headers = build_webhook_headers(
        "wardrobe.cutout.done",
        payload,
        secret,
        timestamp=1_700_000_100,
        delivery_id="deliv_01",
    )
    assert headers[EVENT_HEADER] == "wardrobe.cutout.done"
    assert headers["X-Wardrobe-Delivery"] == "deliv_01"
    assert SIGNATURE_HEADER in headers

    rc = cli_main(["--payload", payload, "--secret", secret, "--timestamp", "1700000100"])
    assert rc == 0
    signed = json.loads(capsys.readouterr().out)["value"]

    rc_verify = cli_main([
        "--payload",
        payload,
        "--secret",
        secret,
        "--signature",
        signed,
        "--timestamp",
        "1700000120",
    ])
    assert rc_verify == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["valid"] is True
