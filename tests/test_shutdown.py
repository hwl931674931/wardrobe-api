"""Unit tests for app.shutdown.ShutdownCoordinator."""
from __future__ import annotations

import asyncio

from app.shutdown import ShutdownCoordinator


def test_shutdown_coordinator_drains_fast_and_cancels_stuck_tasks():
    async def run():
        coord = ShutdownCoordinator()
        completed = []

        async def fast():
            await asyncio.sleep(0.02)
            completed.append("fast")

        async def stuck():
            await asyncio.sleep(5.0)

        coord.track(asyncio.create_task(fast()))
        coord.track(asyncio.create_task(stuck()))
        assert coord.active_count == 2

        cancelled = await coord.drain(timeout=0.15)
        assert coord.is_shutting_down is True
        assert completed == ["fast"]
        assert cancelled == 1

    asyncio.run(run())
