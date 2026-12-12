"""Redis-backed rate limiter with graceful in-process fallback (SRS Section 8)."""

from __future__ import annotations

import ipaddress
import time
from collections.abc import Callable, Coroutine
from functools import lru_cache
from typing import Any

from fastapi import Request, Response, status

from joddi.core.config import get_settings
from joddi.core.errors import AppError, ErrorCode
from joddi.core.redis import fallback_rate_limiter, get_redis_client

type IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


@lru_cache(maxsize=8)
def _parse_trusted_networks(entries: tuple[str, ...]) -> tuple[IPNetwork, ...]:
    networks: list[IPNetwork] = []
    for raw in entries:
        cleaned = raw.strip()
        if not cleaned:
            continue
        try:
            networks.append(ipaddress.ip_network(cleaned, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _is_trusted_proxy(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
    trusted_networks: tuple[IPNetwork, ...],
) -> bool:
    return any(addr in net for net in trusted_networks)


def extract_client_ip(request: Request) -> str | None:
    """Return validated client IP, honoring X-Forwarded-For only from trusted proxies."""
    peer_host = request.client.host if request.client and request.client.host else None
    if not peer_host:
        return None
    try:
        peer_ip = ipaddress.ip_address(peer_host)
    except ValueError:
        return None

    trusted_networks = _parse_trusted_networks(tuple(get_settings().trusted_proxy_ips))
    if trusted_networks and _is_trusted_proxy(peer_ip, trusted_networks):
        forwarded_headers = request.headers.getlist("x-forwarded-for")
        if forwarded_headers:
            forwarded = ",".join(forwarded_headers)
            # Walk right-to-left skipping trusted proxies to prevent leftmost-header spoofing.
            for part in reversed(forwarded.split(",")):
                candidate = part.strip()
                if not candidate:
                    continue
                try:
                    cand_ip = ipaddress.ip_address(candidate)
                except ValueError:
                    break
                if not _is_trusted_proxy(cand_ip, trusted_networks):
                    return str(cand_ip)

    return str(peer_ip)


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


async def enforce_rate_limit(
    request: Request,
    response: Response | None,
    *,
    scope: str,
    subject: str,
    limit: int,
    window_seconds: int = 60,
) -> None:
    """Enforce a rate limit bucket and attach X-RateLimit-* headers."""
    bucket_key = f"rl:{scope}:{subject}"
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
    if response is not None:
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


def rate_limit_dependency(
    scope: str,
    *,
    limit: int,
    window_seconds: int = 60,
) -> Callable[[Request, Response], Coroutine[Any, Any, None]]:
    """FastAPI dependency enforcing per-IP rate limits and emitting X-RateLimit-* headers."""

    async def _dependency(request: Request, response: Response) -> None:
        client_id = extract_client_ip(request) or "unknown"
        await enforce_rate_limit(
            request,
            response,
            scope=scope,
            subject=client_id,
            limit=limit,
            window_seconds=window_seconds,
        )

    return _dependency
