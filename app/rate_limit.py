"""全局上游并发信号量。

说明：按用户/IP 的滑动窗口限流与日配额已统一在 storage.py 中基于 SQLite BEGIN IMMEDIATE 原子实现。
"""
import asyncio

from . import config


class GlobalConcurrency:
    """全局并发信号量，限制同时调上游 AI 接口的请求数。"""

    def __init__(self):
        self._sem = asyncio.Semaphore(config.GLOBAL_CONCURRENCY)

    async def acquire(self):
        await self._sem.acquire()

    def release(self):
        self._sem.release()


global_concurrency = GlobalConcurrency()
