"""Non-secret security posture & runtime configuration summary."""
from __future__ import annotations

from collections.abc import Mapping
import os
from typing import Any


def _is_true(value: str | None) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def build_posture_summary(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return a sanitized summary of active provider and security toggles.

    Never includes secret values, API keys, or upstream URLs.
    """
    src = os.environ if env is None else env
    hosts_raw = str(src.get("ALLOWED_IMAGE_HOSTS", "")).strip()
    allowlist_count = len([h for h in hosts_raw.split(",") if h.strip()]) if hosts_raw else 0

    redis_enabled = bool(
        str(src.get("REDIS_URL", "")).strip() or str(src.get("REDIS_HOST", "")).strip()
    )

    return {
        "provider": str(src.get("PROVIDER", "arcai")).strip() or "arcai",
        "docs_enabled": _is_true(src.get("ENABLE_DOCS", "false")),
        "metrics_enabled": _is_true(src.get("METRICS_ENABLED", "false")),
        "direct_upload_enabled": _is_true(src.get("ALLOW_DIRECT_FILE_UPLOAD", "false")),
        "one_time_download": _is_true(src.get("ONE_TIME_DOWNLOAD", "false")),
        "redis_enabled": redis_enabled,
        "allowed_image_host_count": allowlist_count,
    }
