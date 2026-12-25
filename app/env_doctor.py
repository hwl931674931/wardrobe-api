"""Pre-flight environment doctor CLI (`python -m app.env_doctor`).

Verifies configuration completeness and production hardening without ever printing secrets.
"""
from __future__ import annotations

import os
import sys
from typing import Any

from app.health_summary import build_posture_summary
from app.readiness import evaluate_readiness


def run_env_doctor(env: dict[str, str] | None = None) -> dict[str, Any]:
    src = os.environ if env is None else env
    readiness = evaluate_readiness(src)
    warnings: list[str] = []

    if str(src.get("ENABLE_DOCS", "false")).strip().lower() == "true":
        warnings.append("ENABLE_DOCS is true; disable Swagger/ReDoc in production.")
    if str(src.get("ALLOW_DIRECT_FILE_UPLOAD", "false")).strip().lower() == "true":
        warnings.append("ALLOW_DIRECT_FILE_UPLOAD is true; disable direct upload in production.")
    if not str(src.get("ALLOWED_IMAGE_HOSTS", "")).strip():
        warnings.append("ALLOWED_IMAGE_HOSTS is empty; restrict to trusted image hosts before public exposure.")

    return {
        "ok": readiness["ready"],
        "checks": readiness["checks"],
        "warnings": warnings,
        "posture": build_posture_summary(src),
    }


def main() -> int:
    report = run_env_doctor()
    for name, passed in report["checks"].items():
        print(f"{'PASS' if passed else 'FAIL'} [{name}]")
    for warn in report["warnings"]:
        print(f"WARN {warn}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
