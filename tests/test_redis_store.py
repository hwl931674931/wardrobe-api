"""Unit tests for optional Redis multi-worker coordinator and shared circuit breaker."""
from __future__ import annotations

from typing import Any

from app.circuit_breaker import ChannelCircuitBreaker
from app.redis_store import RedisCoordinator


class _FakePipeline:
    def __init__(self, redis_client: "_FakeRedis") -> None:
        self._r = redis_client
        self._ops: list[tuple[str, tuple[Any, ...]]] = []

    def get(self, key: str) -> "_FakePipeline":
        self._ops.append(("get", (key,)))
        return self

    def delete(self, key: str) -> "_FakePipeline":
        self._ops.append(("delete", (key,)))
        return self

    def zremrangebyscore(self, key: str, min_s: float, max_s: float) -> "_FakePipeline":
        self._ops.append(("zremrangebyscore", (key, min_s, max_s)))
        return self

    def zcard(self, key: str) -> "_FakePipeline":
        self._ops.append(("zcard", (key,)))
        return self

    def zadd(self, key: str, mapping: dict[str, float]) -> "_FakePipeline":
        self._ops.append(("zadd", (key, mapping)))
        return self

    def expire(self, key: str, seconds: int) -> "_FakePipeline":
        self._ops.append(("expire", (key, seconds)))
        return self

    def execute(self) -> list[Any]:
        results: list[Any] = []
        for op, args in self._ops:
            results.append(getattr(self._r, op)(*args))
        self._ops.clear()
        return results


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, Any] = {}
        self.zsets: dict[str, dict[str, float]] = {}

    def ping(self) -> bool:
        return True

    def setex(self, key: str, ttl: int, value: Any) -> bool:
        self.kv[key] = value
        return True

    def get(self, key: str) -> Any:
        return self.kv.get(key)

    def delete(self, *keys: str) -> int:
        count = 0
        for key in keys:
            if key in self.kv:
                del self.kv[key]
                count += 1
        return count

    def exists(self, key: str) -> int:
        return 1 if key in self.kv else 0

    def incr(self, key: str) -> int:
        val = int(self.kv.get(key, 0)) + 1
        self.kv[key] = val
        return val

    def expire(self, key: str, seconds: int) -> bool:
        return True

    def zremrangebyscore(self, key: str, min_s: float, max_s: float) -> int:
        z = self.zsets.setdefault(key, {})
        to_del = [m for m, s in z.items() if min_s <= s <= max_s]
        for m in to_del:
            del z[m]
        return len(to_del)

    def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        z = self.zsets.setdefault(key, {})
        z.update(mapping)
        return len(mapping)

    def pipeline(self) -> _FakePipeline:
        return _FakePipeline(self)


def test_disabled_redis_coordinator_degrades_gracefully():
    coord = RedisCoordinator(client=None)
    assert coord.enabled is False
    assert coord.ping() is False
    assert coord.set_task_image("k1", b"png") is False
    assert coord.pop_task_image("k1") is None
    assert coord.allow_sliding_window("u1", 5) is None
    assert coord.cb_is_open("openai") is None


def test_redis_coordinator_hot_image_cache_and_sliding_window():
    fake = _FakeRedis()
    coord = RedisCoordinator(client=fake, key_prefix="test")
    assert coord.enabled is True
    assert coord.ping() is True

    # Worker A stores image, Worker B pops it atomically
    assert coord.set_task_image("task-123", b"\x89PNGdata", ttl=120) is True
    assert coord.pop_task_image("task-123") == b"\x89PNGdata"
    assert coord.pop_task_image("task-123") is None

    # Distributed sliding window rate limiter
    assert coord.allow_sliding_window("gen:u1", limit=2, window_sec=60.0, now=1000.0) is True
    assert coord.allow_sliding_window("gen:u1", limit=2, window_sec=60.0, now=1010.0) is True
    assert coord.allow_sliding_window("gen:u1", limit=2, window_sec=60.0, now=1020.0) is False
    # After window passes, allowed again
    assert coord.allow_sliding_window("gen:u1", limit=2, window_sec=60.0, now=1065.0) is True


def test_shared_circuit_breaker_propagates_open_state_across_workers():
    fake = _FakeRedis()
    coord = RedisCoordinator(client=fake, key_prefix="test")

    worker_a = ChannelCircuitBreaker(failure_threshold=2, cooldown_seconds=30.0, redis_backend=coord)
    worker_b = ChannelCircuitBreaker(failure_threshold=2, cooldown_seconds=30.0, redis_backend=coord)

    assert worker_b.allow_request("openai") is True
    worker_a.record_failure("openai")
    assert worker_b.allow_request("openai") is True

    # Second failure trips shared breaker -> Worker B immediately sees OPEN!
    assert worker_a.record_failure("openai") == "open"
    assert worker_b.state("openai") == "open"
    assert worker_b.allow_request("openai") is False

    # Recording success clears shared open state
    worker_a.record_success("openai")
    assert worker_b.allow_request("openai") is True
