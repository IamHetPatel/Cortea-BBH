"""Global sliding-window rate limiter (54 req/min across both datasets) + Semaphore(3)."""

from __future__ import annotations

import asyncio
import time
from collections import deque


class GlobalRateLimiter:
    """Enforces Audit Clue's 60 req/min (including rejected calls) & max 4 concurrent requests with safe headroom."""

    def __init__(self, max_per_minute: int = 54, max_concurrent: int = 3) -> None:
        self.max_per_minute = max_per_minute
        self.max_concurrent = max_concurrent
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()
        self._sem = asyncio.Semaphore(max_concurrent)

    async def acquire(self) -> None:
        await self._sem.acquire()
        try:
            while True:
                async with self._lock:
                    now = time.monotonic()
                    while self._timestamps and (now - self._timestamps[0]) >= 60.0:
                        self._timestamps.popleft()
                    if len(self._timestamps) < self.max_per_minute:
                        self._timestamps.append(now)
                        return
                    sleep_for = max(60.0 - (now - self._timestamps[0]) + 0.05, 0.05)
                await asyncio.sleep(sleep_for)
        except BaseException:
            self._sem.release()
            raise

    def release(self) -> None:
        self._sem.release()


_GLOBAL_LIMITER: GlobalRateLimiter | None = None


def get_global_rate_limiter() -> GlobalRateLimiter:
    global _GLOBAL_LIMITER
    if _GLOBAL_LIMITER is None:
        _GLOBAL_LIMITER = GlobalRateLimiter(max_per_minute=54, max_concurrent=3)
    return _GLOBAL_LIMITER
