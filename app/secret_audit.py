"""Secret strength, entropy, placeholder, and key-separation auditing for env_doctor."""
from __future__ import annotations

from collections.abc import Mapping
import math

_PLACEHOLDER_MARKERS = (
    "replace",
    "changeme",
    "your-",
    "example",
    "placeholder",
    "dummy",
    "secret-here",
    "0123456789",
)


def shannon_entropy_bits(value: str) -> float:
    if not value:
        return 0.0
    length = len(value)
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    entropy = 0.0
    for count in counts.values():
        p = count / length
        entropy -= p * math.log2(p)
    return round(entropy * length, 2)


def audit_secret_strength(name: str, value: str, *, min_len: int = 32, min_unique: int = 8) -> list[str]:
    """Return human-readable security warnings for weak, placeholder, or low-entropy secrets."""
    raw = str(value or "").strip()
    if not raw:
        return [f"{name} is empty."]

    warnings: list[str] = []
    lower = raw.lower()
    if len(raw) < min_len:
        warnings.append(f"{name} is shorter than recommended {min_len} chars (current={len(raw)}).")
    if len(set(raw)) < min_unique or shannon_entropy_bits(raw) < 64.0:
        warnings.append(f"{name} has low entropy; generate with `openssl rand -hex 32`.")
    if any(marker in lower for marker in _PLACEHOLDER_MARKERS):
        warnings.append(f"{name} looks like a placeholder/example secret; rotate immediately.")
    return warnings


def audit_signing_posture(env: Mapping[str, str]) -> list[str]:
    """Audit secret separation, strength, and proxy/metrics hardening across env variables."""
    warnings: list[str] = []
    relay = str(env.get("RELAY_SIGNING_SECRET", "") or "").strip()
    task = str(env.get("TASK_SIGNING_SECRET", "") or "").strip()
    prev = str(env.get("RELAY_SIGNING_SECRET_PREVIOUS", "") or "").strip()

    if relay:
        warnings.extend(audit_secret_strength("RELAY_SIGNING_SECRET", relay))
    if task:
        warnings.extend(audit_secret_strength("TASK_SIGNING_SECRET", task))
    if relay and task and relay == task:
        warnings.append("RELAY_SIGNING_SECRET and TASK_SIGNING_SECRET must not be identical (violates key separation).")
    if prev:
        warnings.append("RELAY_SIGNING_SECRET_PREVIOUS is active; clear it once key rotation finishes.")

    metrics_on = str(env.get("METRICS_ENABLED", "false")).strip().lower() in ("1", "true", "yes", "on")
    metrics_token = str(env.get("METRICS_TOKEN", "") or "").strip()
    if metrics_on and not metrics_token:
        warnings.append("METRICS_ENABLED is true without METRICS_TOKEN; restrict /health/metrics via Nginx or set METRICS_TOKEN.")

    trusted = str(env.get("TRUSTED_PROXIES", "") or "").strip()
    if trusted == "*":
        warnings.append("TRUSTED_PROXIES='*' trusts X-Real-IP from any caller; restrict to reverse-proxy CIDRs.")

    return warnings
