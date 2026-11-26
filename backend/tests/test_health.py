"""Smoke tests for health, readiness, error envelope, security helpers, and MockAIProvider."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from httpx import AsyncClient

from finora.core.config import Settings
from finora.core.redis import InProcessRateLimiter
from finora.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    mask_account_number,
    verify_password,
)
from finora.modules.ai.provider import ChatMessage, MockAIProvider, get_ai_provider


async def test_health_endpoint(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    # X-Request-ID must always be a valid UUID
    assert UUID(response.headers["X-Request-ID"])


async def test_ready_endpoint_when_db_up_and_redis_down(client: AsyncClient) -> None:
    with (
        patch(
            "finora.modules.system.router.check_database_health", new=AsyncMock(return_value=True)
        ),
        patch("finora.modules.system.router.check_redis_health", new=AsyncMock(return_value=False)),
    ):
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "degraded", "database": "up", "redis": "down"}


async def test_ready_endpoint_when_db_down_returns_503_envelope(client: AsyncClient) -> None:
    with (
        patch(
            "finora.modules.system.router.check_database_health",
            new=AsyncMock(return_value=False),
        ),
        patch("finora.modules.system.router.check_redis_health", new=AsyncMock(return_value=True)),
    ):
        response = await client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert UUID(body["request_id"])


async def test_not_found_returns_standard_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "RESOURCE_NOT_FOUND"
    assert "timestamp" in body
    assert body["request_id"] == response.headers["X-Request-ID"]


def test_argon2id_password_hashing_and_jwt() -> None:
    hashed = hash_password("StrongPassword!2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPassword!2026", hashed) is True
    assert verify_password("WrongPassword!2026", hashed) is False

    token, expires_in = create_access_token(user_id="user-123", role="CUSTOMER")
    assert expires_in == 900
    claims = decode_access_token(token)
    assert claims["sub"] == "user-123"
    assert claims["role"] == "CUSTOMER"
    assert mask_account_number("2004819207") == "****9207"


def test_in_process_rate_limiter() -> None:
    limiter = InProcessRateLimiter()
    allowed_1, rem_1, _ = limiter.check("login:user1", limit=2, window_seconds=60)
    allowed_2, rem_2, _ = limiter.check("login:user1", limit=2, window_seconds=60)
    allowed_3, rem_3, _ = limiter.check("login:user1", limit=2, window_seconds=60)
    assert (allowed_1, rem_1) == (True, 1)
    assert (allowed_2, rem_2) == (True, 0)
    assert (allowed_3, rem_3) == (False, 0)


async def test_mock_ai_provider_bilingual() -> None:
    provider = get_ai_provider(Settings(ai_provider="mock"))
    assert isinstance(provider, MockAIProvider)

    en_resp = await provider.complete([ChatMessage(role="user", content="What is my balance?")])
    assert "Simulated finance assistant" in en_resp.content

    th_resp = await provider.complete([ChatMessage(role="user", content="ยอดเงินคงเหลือเท่าไหร่")])
    assert "Mock AI" in th_resp.content


def test_deepseek_provider_requires_api_key() -> None:
    with pytest.raises(ValueError, match="AI_API_KEY"):
        get_ai_provider(Settings(ai_provider="deepseek", ai_api_key=""))
