"""Graceful shutdown coordinator for tracking and draining in-flight async tasks."""
from __future__ import annotations

import asyncio
from typing import Set


class ShutdownCoordinator:
    """Tracks background asyncio tasks so lifespan shutdown can drain them cleanly."""

    def __init__(self) -> None:
        self._shutting_down = False
        self._tasks: Set[asyncio.Task] = set()

    @property
    def is_shutting_down(self) -> bool:
        return self._shutting_down

    @property
    def active_count(self) -> int:
        return len(self._tasks)

    def track(self, task: asyncio.Task) -> asyncio.Task:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def begin_shutdown(self) -> None:
        self._shutting_down = True

    async def drain(self, timeout: float = 15.0) -> int:
        self.begin_shutdown()
        pending = list(self._tasks)
        if not pending:
            return 0
        _, still_pending = await asyncio.wait(pending, timeout=max(0.1, float(timeout)))
        for task in still_pending:
            task.cancel()
        if still_pending:
            await asyncio.gather(*still_pending, return_exceptions=True)
        return len(still_pending)


shutdown_coordinator = ShutdownCoordinator()
