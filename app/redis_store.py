"""Optional Redis coordinator for multi-worker horizontal scaling.

When neither REDIS_URL nor REDIS_HOST is configured (or redis-py is absent),
all methods degrade cleanly without errors so single-worker SQLite deployments
continue working with zero external dependencies.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

from . import config

logger = logging.getLogger("wardrobe.redis")


class RedisCoordinator:
    """Thin multi-worker adapter for image cache, sliding-window rate limits, and shared circuit state."""

    def __init__(
        self,
        client: Any = None,
        *,
        key_prefix: str | None = None,
        image_ttl: int | None = None,
    ) -> None:
        self._client = client
        self._prefix = (key_prefix or getattr(config, "REDIS_KEY_PREFIX", "wardrobe") or "wardrobe").strip(":")
        self._image_ttl = max(60, int(image_ttl if image_ttl is not None else getattr(config, "REDIS_IMAGE_TTL", 900)))

    @classmethod
    def from_config(cls) -> "RedisCoordinator":
        url = getattr(config, "REDIS_URL", "")
        host = getattr(config, "REDIS_HOST", "")
        if not url and not host:
            return cls(client=None)
        try:
            import redis  # type: ignore[import-untyped]
        except ImportError:
            logger.warning("REDIS_HOST/REDIS_URL configured but `redis` package is not installed; falling back to local memory")
            return cls(client=None)

        try:
            if url:
                client = redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
            else:
                client = redis.Redis(
                    host=host,
                    port=getattr(config, "REDIS_PORT", 6379),
                    password=getattr(config, "REDIS_PASSWORD", "") or None,
                    socket_connect_timeout=2,
                    socket_timeout=2,
                )
            return cls(client=client)
        except Exception as exc:
            logger.warning("Redis initialization failed (%s); falling back to local memory", type(exc).__name__)
            return cls(client=None)

    @property
    def enabled(self) -> bool:
        return self._client is not None

    def _key(self, namespace: str, identifier: str) -> str:
        return f"{self._prefix}:{namespace}:{identifier}"

    def ping(self) -> bool:
        if not self._client:
            return False
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    # ---- Hot source-image cache across workers ----
    def set_task_image(self, task_key: str, image_bytes: bytes, ttl: Optional[int] = None) -> bool:
        if not self._client:
            return False
        try:
            self._client.setex(self._key("img", task_key), int(ttl or self._image_ttl), image_bytes)
            return True
        except Exception as exc:
            logger.warning("Redis set_task_image failed: %s", type(exc).__name__)
            return False

    def pop_task_image(self, task_key: str) -> Optional[bytes]:
        if not self._client:
            return None
        key = self._key("img", task_key)
        try:
            pipe = self._client.pipeline()
            pipe.get(key)
            pipe.delete(key)
            results = pipe.execute()
            raw = results[0] if results else None
            if raw is None:
                return None
            return bytes(raw)
        except Exception as exc:
            logger.warning("Redis pop_task_image failed: %s", type(exc).__name__)
            return None

    # ---- Distributed sliding-window rate limiter ----
    def allow_sliding_window(
        self,
        bucket: str,
        limit: int,
        window_sec: float = 60.0,
        now: Optional[float] = None,
    ) -> Optional[bool]:
        """Returns True/False if Redis answered, or None when Redis is unavailable (caller falls back)."""
        if not self._client:
            return None
        if limit <= 0:
            return True
        ts = float(now if now is not None else time.time())
        cutoff = ts - float(window_sec)
        key = self._key("rl", bucket)
        member = f"{ts:.6f}"
        try:
            pipe = self._client.pipeline()
            pipe.zremrangebyscore(key, 0, cutoff)
            pipe.zcard(key)
            _, count = pipe.execute()
            if int(count) >= limit:
                return False
            pipe2 = self._client.pipeline()
            pipe2.zadd(key, {member: ts})
            pipe2.expire(key, max(1, int(window_sec) + 5))
            pipe2.execute()
            return True
        except Exception as exc:
            logger.warning("Redis allow_sliding_window failed: %s", type(exc).__name__)
            return None

    # ---- Shared vision circuit-breaker state ----
    def cb_is_open(self, channel: str) -> Optional[bool]:
        if not self._client:
            return None
        try:
            return bool(self._client.exists(self._key("cb_open", channel)))
        except Exception:
            return None

    def cb_record_failure(self, channel: str, threshold: int, cooldown_sec: float) -> Optional[str]:
        if not self._client:
            return None
        fail_key = self._key("cb_fail", channel)
        open_key = self._key("cb_open", channel)
        try:
            count = int(self._client.incr(fail_key))
            self._client.expire(fail_key, max(60, int(cooldown_sec) * 2))
            if count >= max(1, int(threshold)):
                self._client.setex(open_key, max(1, int(cooldown_sec)), b"1")
                return "open"
            return "closed"
        except Exception:
            return None

    def cb_record_success(self, channel: str) -> None:
        if not self._client:
            return
        try:
            self._client.delete(self._key("cb_fail", channel), self._key("cb_open", channel))
        except Exception:
            pass


redis_coordinator = RedisCoordinator.from_config()
