"""HMAC-SHA256 outbound webhook signer and replay-protected verifier.

Uses Stripe-style ``t=<unix_ts>,v1=<hex_digest>`` headers with constant-time
comparison, replay tolerance enforcement, and rolling multi-secret support for
zero-downtime webhook key rotation.
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import hashlib
import hmac
import json
import sys
import time
from typing import Any

SIGNATURE_HEADER = "X-Wardrobe-Signature"
EVENT_HEADER = "X-Wardrobe-Event"
DEFAULT_TOLERANCE_SEC = 300


def _to_bytes(payload: bytes | str) -> bytes:
    if isinstance(payload, bytes):
        return payload
    return str(payload).encode("utf-8")


def compute_signature(payload: bytes | str, secret: str, timestamp: int) -> str:
    """Compute a lowercase hex HMAC-SHA256 digest over ``<timestamp>.<payload>``."""
    clean_secret = str(secret or "").strip()
    if not clean_secret:
        raise ValueError("Webhook signing secret must be non-empty")
    body = _to_bytes(payload)
    signed_input = f"{int(timestamp)}.".encode("ascii") + body
    return hmac.new(clean_secret.encode("utf-8"), signed_input, hashlib.sha256).hexdigest()


def sign_webhook_payload(
    payload: bytes | str,
    secret: str,
    *,
    timestamp: int | None = None,
) -> str:
    """Build a ``t=<unix_ts>,v1=<hex>`` signature header value."""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    digest = compute_signature(payload, secret, ts)
    return f"t={ts},v1={digest}"


def build_webhook_headers(
    event_type: str,
    payload: bytes | str,
    secret: str,
    *,
    timestamp: int | None = None,
    delivery_id: str | None = None,
) -> dict[str, str]:
    """Return canonical HTTP headers for a signed outbound webhook delivery."""
    clean_event = str(event_type or "").strip() or "wardrobe.event"
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        EVENT_HEADER: clean_event,
        SIGNATURE_HEADER: sign_webhook_payload(payload, secret, timestamp=timestamp),
    }
    if delivery_id and str(delivery_id).strip():
        headers["X-Wardrobe-Delivery"] = str(delivery_id).strip()
    return headers


def parse_signature_header(header_value: str) -> tuple[int, list[str]]:
    """Parse ``t=<ts>,v1=<hex>[,v1=<hex2>]`` into ``(timestamp, signatures)``."""
    raw = str(header_value or "").strip()
    if not raw:
        raise ValueError("Missing signature header")

    timestamp: int | None = None
    signatures: list[str] = []

    for part in raw.split(","):
        piece = part.strip()
        if not piece or "=" not in piece:
            continue
        key, value = piece.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key == "t":
            try:
                timestamp = int(value)
            except ValueError as exc:
                raise ValueError("Invalid timestamp in signature header") from exc
        elif key == "v1" and value:
            signatures.append(value.lower())

    if timestamp is None or not signatures:
        raise ValueError("Signature header must include both 't' and 'v1' fields")
    return timestamp, signatures


def verify_webhook_signature(
    payload: bytes | str,
    header_value: str,
    secrets: str | Sequence[str],
    *,
    now_ts: int | None = None,
    tolerance_sec: int = DEFAULT_TOLERANCE_SEC,
) -> dict[str, Any]:
    """Verify HMAC-SHA256 webhook signature with replay window & rolling-key support."""
    secret_list = [secrets] if isinstance(secrets, str) else list(secrets)
    clean_secrets = [str(s).strip() for s in secret_list if str(s or "").strip()]
    if not clean_secrets:
        return {"valid": False, "reason": "NO_SECRETS_CONFIGURED", "timestamp": None}

    try:
        ts, supplied_sigs = parse_signature_header(header_value)
    except ValueError as exc:
        return {"valid": False, "reason": f"MALFORMED_HEADER: {exc}", "timestamp": None}

    now = int(time.time()) if now_ts is None else int(now_ts)
    max_skew = max(0, int(tolerance_sec))
    if max_skew > 0 and abs(now - ts) > max_skew:
        return {
            "valid": False,
            "reason": "TIMESTAMP_OUT_OF_TOLERANCE",
            "timestamp": ts,
            "skew_sec": abs(now - ts),
        }

    # Evaluate every candidate secret/signature pair without short-circuiting on secret order.
    matched = False
    matched_index: int | None = None
    for idx, secret in enumerate(clean_secrets):
        expected = compute_signature(payload, secret, ts)
        for candidate in supplied_sigs:
            if hmac.compare_digest(expected, candidate):
                matched = True
                if matched_index is None:
                    matched_index = idx

    if not matched:
        return {"valid": False, "reason": "SIGNATURE_MISMATCH", "timestamp": ts}

    return {
        "valid": True,
        "reason": "OK",
        "timestamp": ts,
        "matched_secret_index": matched_index,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sign or verify Wardrobe outbound webhook payloads (HMAC-SHA256)."
    )
    parser.add_argument("--payload", required=True, help="Raw JSON payload string")
    parser.add_argument("--secret", required=True, help="Primary HMAC signing secret")
    parser.add_argument("--previous-secret", default="", help="Optional previous rolling secret")
    parser.add_argument("--signature", default="", help="Existing signature header to verify")
    parser.add_argument("--timestamp", type=int, default=None, help="Explicit Unix timestamp")
    parser.add_argument("--tolerance", type=int, default=DEFAULT_TOLERANCE_SEC, help="Replay window (sec)")
    args = parser.parse_args(argv)

    if args.signature:
        secrets = [args.secret] + ([args.previous_secret] if args.previous_secret else [])
        result = verify_webhook_signature(
            args.payload,
            args.signature,
            secrets,
            now_ts=args.timestamp,
            tolerance_sec=args.tolerance,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["valid"] else 1

    sig = sign_webhook_payload(args.payload, args.secret, timestamp=args.timestamp)
    print(json.dumps({"header": SIGNATURE_HEADER, "value": sig}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
