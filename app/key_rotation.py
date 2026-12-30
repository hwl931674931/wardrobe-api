"""Zero-downtime RELAY_SIGNING_SECRET rotation planner and CLI (`python -m app.key_rotation`)."""
from __future__ import annotations

from collections.abc import Mapping
import json
import os
import secrets
import sys
from typing import Any

from .secret_audit import audit_secret_strength


def generate_hex_secret(nbytes: int = 32) -> str:
    """Generate a cryptographically secure lowercase hex secret (>= 32 bytes / 256 bits)."""
    size = max(32, int(nbytes))
    return secrets.token_hex(size)


def audit_rotation_readiness(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Inspect current RELAY_SIGNING_SECRET rotation state without exposing secret values."""
    src = os.environ if env is None else env
    primary = str(src.get("RELAY_SIGNING_SECRET", "") or "").strip()
    previous = str(src.get("RELAY_SIGNING_SECRET_PREVIOUS", "") or "").strip()
    max_ttl = int(str(src.get("MAX_TOKEN_TTL", "600") or "600").strip() or "600")

    warnings: list[str] = []
    if not primary:
        warnings.append("RELAY_SIGNING_SECRET is missing.")
    else:
        warnings.extend(audit_secret_strength("RELAY_SIGNING_SECRET", primary))
    if previous and primary and previous == primary:
        warnings.append("RELAY_SIGNING_SECRET_PREVIOUS equals RELAY_SIGNING_SECRET; clear previous key.")

    stage = "unconfigured" if not primary else ("rotation_in_progress" if previous else "steady")
    return {
        "stage": stage,
        "primary_configured": bool(primary),
        "previous_configured": bool(previous),
        "recommended_drain_seconds": max(60, max_ttl),
        "warnings": warnings,
    }


def plan_key_rotation(env: Mapping[str, str] | None = None, *, new_secret: str | None = None) -> dict[str, Any]:
    """Build a concrete 2-phase zero-downtime key rotation runbook without leaking old secrets."""
    readiness = audit_rotation_readiness(env)
    candidate = str(new_secret or generate_hex_secret(32)).strip()
    drain_sec = readiness["recommended_drain_seconds"]

    return {
        "current_stage": readiness["stage"],
        "new_secret_preview": f"{candidate[:6]}...{candidate[-4:]}",
        "new_secret_len": len(candidate),
        "new_secret": candidate,
        "drain_seconds": drain_sec,
        "steps": [
            "1. Copy current RELAY_SIGNING_SECRET into RELAY_SIGNING_SECRET_PREVIOUS in wardrobe-api .env.",
            "2. Set RELAY_SIGNING_SECRET to the newly generated 64-hex secret and restart wardrobe-api.",
            "3. Update RELAY_SIGNING_SECRET in WeChat CloudBase aiGateway environment variables.",
            f"4. Wait at least {drain_sec} seconds (MAX_TOKEN_TTL) for old-key tokens to expire naturally.",
            "5. Remove RELAY_SIGNING_SECRET_PREVIOUS from wardrobe-api .env, restart, and run `python -m app.env_doctor`.",
        ],
        "warnings": readiness["warnings"],
    }


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    args = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in args
    if "--audit" in args:
        report = audit_rotation_readiness()
    else:
        report = plan_key_rotation()
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if "steps" in report:
            print(f"Stage: {report['current_stage']} | Drain window: {report['drain_seconds']}s")
            print(f"Generated RELAY_SIGNING_SECRET: {report['new_secret']}")
            for step in report["steps"]:
                print(f"  {step}")
        else:
            print(f"Stage: {report['stage']} | Warnings: {len(report['warnings'])}")
            for w in report["warnings"]:
                print(f"  - {w}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
