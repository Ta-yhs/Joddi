"""Redis client wrapper and in-process fallback rate limiter (SRS Section 8)."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from redis.asyncio import Redis

from joddi.core.config import get_settings

_redis_client: Redis | None = None


def get_redis_client() -> Redis:
    """Return singleton async Redis client."""
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = Redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
        )
    return _redis_client


async def check_redis_health() -> bool:
    """Return True if Redis responds to PING; non-fatal if unavailable."""
    try:
        client = get_redis_client()
        result: bool = bool(await client.ping())
        return result
    except Exception:
        return False


async def close_redis_client() -> None:
    """Close Redis connection pool during shutdown."""
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


class InProcessRateLimiter:
    """Sliding-window in-process fallback used when Redis is unavailable."""

    def __init__(self, max_buckets: int = 10_000) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._max_buckets = max_buckets

    def _evict_expired(self, cutoff: float) -> None:
        stale_keys = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale_keys:
            del self._buckets[k]
        while len(self._buckets) >= self._max_buckets:
            oldest_key = next(iter(self._buckets))
            del self._buckets[oldest_key]

    def check(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int, int]:
        """Return (allowed, remaining, reset_epoch_seconds)."""
        now = time.time()
        cutoff = now - window_seconds
        if key not in self._buckets and len(self._buckets) >= self._max_buckets:
            self._evict_expired(cutoff)

        bucket = self._buckets[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        reset_at = int(now + window_seconds)
        if len(bucket) >= limit:
            return False, 0, reset_at

        bucket.append(now)
        remaining = max(0, limit - len(bucket))
        return True, remaining, reset_at


fallback_rate_limiter = InProcessRateLimiter()
