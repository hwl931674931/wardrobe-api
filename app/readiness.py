"""Non-secret configuration and storage readiness checks for wardrobe-api."""
from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app import config


def _is_valid_https_url(value: str) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    return parsed.scheme == "https" and bool(parsed.hostname)


def _is_dir_writable(path_str: str) -> bool:
    try:
        target = Path(path_str)
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".ready_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def evaluate_readiness(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Check runtime readiness without ever exposing secrets or raw env values."""
    src = os.environ if env is None else env
    provider = str(src.get("PROVIDER", getattr(config, "PROVIDER", "arcai")) or "arcai").strip().lower()
    relay_secret = str(src.get("RELAY_SIGNING_SECRET", getattr(config, "RELAY_SIGNING_SECRET", "")) or "").strip()
    task_secret = str(src.get("TASK_SIGNING_SECRET", getattr(config, "TASK_SIGNING_SECRET", "")) or "").strip()
    data_dir = str(src.get("DATA_DIR", getattr(config, "DATA_DIR", "/app/data")) or "/app/data").strip()

    if provider == "openai_compat":
        base_url = str(src.get("OPENAI_COMPAT_BASE_URL", "") or "").strip()
        image_key = str(src.get("OPENAI_COMPAT_API_KEY", "") or "").strip()
    elif provider == "aliyun_dashscope":
        base_url = str(src.get("ALIYUN_IMAGE_BASE_URL", "") or "").strip()
        image_key = str(src.get("ALIYUN_API_KEY", "") or "").strip()
    else:
        base_url = str(src.get("ARCAI_BASE_URL", getattr(config, "ARCAI_BASE_URL", "")) or "").strip()
        image_key = str(src.get("ARCAI_IMAGE_API_KEY", getattr(config, "ARCAI_IMAGE_API_KEY", "")) or "").strip()

    checks = {
        "relay_signing_secret": len(relay_secret) >= 16,
        "task_signing_secret": len(task_secret) >= 16,
        "upstream_base_url_https": _is_valid_https_url(base_url),
        "upstream_image_key": bool(image_key),
        "data_dir_writable": _is_dir_writable(data_dir),
    }
    redis_configured = bool(
        str(src.get("REDIS_URL", getattr(config, "REDIS_URL", "")) or "").strip()
        or str(src.get("REDIS_HOST", getattr(config, "REDIS_HOST", "")) or "").strip()
    )
    ready = all(checks.values())
    return {
        "version": "1.4.0",
        "status": "ready" if ready else "degraded",
        "ready": ready,
        "provider": provider,
        "redis_configured": redis_configured,
        "checks": checks,
    }
