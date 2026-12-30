"""Thread-safe IP auth-failure brute-force guard (temporary cooldown on repeated 401/replay)."""
from __future__ import annotations

from collections import deque
from threading import Lock
import time
from typing import Callable

from . import config
from .metrics import metrics


class AuthFailureGuard:
    """Tracks auth failures per client IP in a sliding window and temporarily bans abusive IPs."""

    def __init__(
        self,
        *,
        threshold: int | None = None,
        window_sec: int | None = None,
        ban_sec: int | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._threshold_override = threshold
        self._window_override = window_sec
        self._ban_override = ban_sec
        self._clock = clock or time.monotonic
        self._lock = Lock()
        self._failures: dict[str, deque[float]] = {}
        self._banned_until: dict[str, float] = {}

    def _threshold(self) -> int:
        if self._threshold_override is not None:
            return max(0, int(self._threshold_override))
        return max(0, int(getattr(config, "AUTH_FAIL_BAN_THRESHOLD", 20)))

    def _window(self) -> float:
        if self._window_override is not None:
            return max(1.0, float(self._window_override))
        return max(1.0, float(getattr(config, "AUTH_FAIL_WINDOW_SEC", 300)))

    def _ban_duration(self) -> float:
        if self._ban_override is not None:
            return max(1.0, float(self._ban_override))
        return max(1.0, float(getattr(config, "AUTH_FAIL_BAN_SEC", 300)))

    def retry_after_if_banned(self, ip: str) -> int:
        """Return remaining ban seconds (>0) if IP is currently banned, else 0."""
        if self._threshold() <= 0 or not ip:
            return 0
        now = self._clock()
        with self._lock:
            until = self._banned_until.get(ip, 0.0)
            if until <= 0.0:
                return 0
            if now >= until:
                self._banned_until.pop(ip, None)
                return 0
            return max(1, int(until - now))

    def record_failure(self, ip: str) -> bool:
        """Record an auth failure; returns True if this failure triggered a temporary ban."""
        threshold = self._threshold()
        if threshold <= 0 or not ip:
            return False
        now = self._clock()
        cutoff = now - self._window()
        with self._lock:
            dq = self._failures.setdefault(ip, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            dq.append(now)
            if len(dq) >= threshold:
                self._banned_until[ip] = now + self._ban_duration()
                dq.clear()
                metrics.inc("security_auth_ban_total")
                return True
        metrics.inc("security_auth_fail_total")
        return False

    def record_success(self, ip: str) -> None:
        if not ip:
            return
        with self._lock:
            self._failures.pop(ip, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._banned_until.clear()


auth_failure_guard = AuthFailureGuard()
