"""Unit tests for app.rate_limit.GlobalConcurrency."""
from __future__ import annotations

import asyncio

from app import config
from app.rate_limit import GlobalConcurrency


def test_global_concurrency_caps_simultaneous_workers(monkeypatch):
    monkeypatch.setattr(config, "GLOBAL_CONCURRENCY", 2)
    limiter = GlobalConcurrency()

    active = 0
    peak = 0

    async def worker():
        nonlocal active, peak
        await limiter.acquire()
        try:
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.02)
        finally:
            active -= 1
            limiter.release()

    async def run():
        await asyncio.gather(*(worker() for _ in range(6)))

    asyncio.run(run())
    assert peak == 2
    assert active == 0
