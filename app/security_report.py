"""Unified offline production security compliance report CLI (`python -m app.security_report`)."""
from __future__ import annotations

from collections.abc import Mapping
import json
import sys
from typing import Any

from fastapi import FastAPI

from .env_doctor import run_env_doctor
from .key_rotation import audit_rotation_readiness
from .openapi_export import audit_openapi_security_surface, export_openapi_schema


def generate_security_report(
    app: FastAPI,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Aggregate env_doctor, secret entropy, key rotation, and OpenAPI auth-surface checks."""
    doctor = run_env_doctor(env)
    rotation = audit_rotation_readiness(env)
    schema = export_openapi_schema(app)
    openapi_audit = audit_openapi_security_surface(schema)

    all_warnings: list[str] = list(doctor.get("warnings") or [])
    for w in rotation.get("warnings") or []:
        if w not in all_warnings:
            all_warnings.append(w)

    passed = bool(doctor.get("ok")) and bool(openapi_audit.get("ok")) and len(all_warnings) == 0
    grade = "A+" if passed else ("B" if bool(doctor.get("ok")) and bool(openapi_audit.get("ok")) else "C")

    return {
        "passed": passed,
        "grade": grade,
        "doctor_ok": bool(doctor.get("ok")),
        "openapi_auth_ok": bool(openapi_audit.get("ok")),
        "v1_route_count": int(openapi_audit.get("v1_route_count") or 0),
        "rotation_stage": rotation.get("stage", "unknown"),
        "warning_count": len(all_warnings),
        "warnings": all_warnings,
        "openapi_findings": list(openapi_audit.get("findings") or []),
    }


def render_markdown_report(report: Mapping[str, Any]) -> str:
    """Format a security compliance report into a concise, non-secret Markdown checklist."""
    status_emoji = "PASS" if report.get("passed") else "ATTN"
    lines = [
        f"# wardrobe-api Security Compliance Report ({status_emoji} · Grade {report.get('grade', 'N/A')})",
        "",
        f"- **Env Doctor**: {'PASS' if report.get('doctor_ok') else 'FAIL'}",
        f"- **OpenAPI `/v1/*` Auth Surface**: {'PASS' if report.get('openapi_auth_ok') else 'FAIL'} ({report.get('v1_route_count', 0)} routes audited)",
        f"- **Key Rotation Stage**: `{report.get('rotation_stage', 'unknown')}`",
        f"- **Warnings**: {report.get('warning_count', 0)}",
    ]
    warnings = list(report.get("warnings") or [])
    if warnings:
        lines.append("")
        lines.append("## Warnings")
        for w in warnings:
            lines.append(f"- {w}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    from app.main import app as fastapi_app

    args = list(sys.argv[1:] if argv is None else argv)
    report = generate_security_report(fastapi_app)
    if "--json" in args:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown_report(report), end="")
    return 0 if report["doctor_ok"] and report["openapi_auth_ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
