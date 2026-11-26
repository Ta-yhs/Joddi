"""Redis-backed rate limiter with graceful in-process fallback (SRS Section 8)."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response, status

from finora.core.errors import AppError, ErrorCode
from finora.core.redis import fallback_rate_limiter, get_redis_client


async def check_rate_limit(
    key: str,
    *,
    limit: int,
    window_seconds: int = 60,
) -> tuple[bool, int, int]:
    """Check rate limit via Redis, falling back to in-process sliding window if Redis is down."""
    try:
        client = get_redis_client()
        pipe = client.pipeline(transaction=True)
        pipe.incr(key)
        pipe.ttl(key)
        count_raw, ttl_raw = await pipe.execute()
        count = int(count_raw)
        ttl = int(ttl_raw)
        if ttl < 0:
            await client.expire(key, window_seconds)
            ttl = window_seconds

        reset_epoch = int(time.time()) + max(1, ttl)
        allowed = count <= limit
        remaining = max(0, limit - count)
        return allowed, remaining, reset_epoch
    except Exception:
        return fallback_rate_limiter.check(key, limit=limit, window_seconds=window_seconds)


def reset_fallback_rate_limiter() -> None:
    """Clear in-process rate limiter buckets (used in automated tests)."""
    fallback_rate_limiter._buckets.clear()


def _extract_client_key(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def rate_limit_dependency(
    scope: str,
    *,
    limit: int,
    window_seconds: int = 60,
) -> Callable[[Request, Response], Coroutine[Any, Any, None]]:
    """FastAPI dependency enforcing rate limits and emitting X-RateLimit-* response headers."""

    async def _dependency(request: Request, response: Response) -> None:
        client_id = _extract_client_key(request)
        bucket_key = f"rl:{scope}:{client_id}"
        allowed, remaining, reset_epoch = await check_rate_limit(
            bucket_key,
            limit=limit,
            window_seconds=window_seconds,
        )

        headers = {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": str(reset_epoch),
        }
        request.state.rate_limit_headers = headers
        for header_name, header_val in headers.items():
            response.headers[header_name] = header_val

        if not allowed:
            retry_after = max(1, reset_epoch - int(time.time()))
            raise AppError(
                code=ErrorCode.RATE_LIMIT_EXCEEDED,
                message="Too many requests. Please retry later.",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={**headers, "Retry-After": str(retry_after)},
            )

    return _dependency
