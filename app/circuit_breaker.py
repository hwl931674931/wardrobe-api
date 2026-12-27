"""Thread-safe per-channel circuit breaker with optional Redis multi-worker sync."""
from __future__ import annotations

from threading import Lock
import time
from typing import Any, Callable


class ChannelCircuitBreaker:
    """Tracks consecutive upstream failures per channel: CLOSED -> OPEN -> HALF_OPEN."""

    def __init__(
        self,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
        redis_backend: Any = None,
    ) -> None:
        self._threshold = max(1, int(failure_threshold))
        self._cooldown = max(1.0, float(cooldown_seconds))
        self._clock = clock or time.monotonic
        self._redis = redis_backend
        self._lock = Lock()
        self._failures: dict[str, int] = {}
        self._opened_until: dict[str, float] = {}

    def set_redis_backend(self, backend: Any) -> None:
        self._redis = backend

    def state(self, channel: str) -> str:
        if self._redis is not None and getattr(self._redis, "enabled", False):
            shared_open = self._redis.cb_is_open(channel)
            if shared_open is True:
                return "open"
        now = self._clock()
        with self._lock:
            until = self._opened_until.get(channel, 0.0)
            if until <= 0.0:
                return "closed"
            if now < until:
                return "open"
            return "half_open"

    def allow_request(self, channel: str) -> bool:
        return self.state(channel) != "open"

    def record_success(self, channel: str) -> None:
        if self._redis is not None and getattr(self._redis, "enabled", False):
            self._redis.cb_record_success(channel)
        with self._lock:
            self._failures.pop(channel, None)
            self._opened_until.pop(channel, None)

    def record_failure(self, channel: str) -> str:
        shared_state: str | None = None
        if self._redis is not None and getattr(self._redis, "enabled", False):
            shared_state = self._redis.cb_record_failure(channel, self._threshold, self._cooldown)
        now = self._clock()
        with self._lock:
            count = self._failures.get(channel, 0) + 1
            self._failures[channel] = count
            if count >= self._threshold or shared_state == "open":
                self._opened_until[channel] = now + self._cooldown
                return "open"
            return "closed"

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._opened_until.clear()


vision_circuit_breaker = ChannelCircuitBreaker()
