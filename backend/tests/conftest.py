"""Pytest shared fixtures for Joddi Lite backend tests."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import suppress

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure test runs never call live external AI providers by default
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("AI_PROVIDER", "mock")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-at-least-32-characters-long")

DEFAULT_TEST_APP_DB_URL = (
    "postgresql+asyncpg://joddi_app:joddi_app_dev_pw@localhost:5432/joddi_test"
)
DEFAULT_TEST_MIGRATOR_DB_URL = (
    "postgresql+asyncpg://joddi_migrator:joddi_migrator_dev_pw@localhost:5432/joddi_test"
)

from joddi.core.config import get_settings  # noqa: E402
from joddi.core.database import get_db_session, get_db_session_factory  # noqa: E402
from joddi.core.email import clear_test_email_outbox  # noqa: E402
from joddi.core.rate_limit import reset_fallback_rate_limiter  # noqa: E402
from joddi.core.redis import close_redis_client, get_redis_client  # noqa: E402
from joddi.main import create_app  # noqa: E402


@pytest.fixture(autouse=True)
async def _reset_rate_limiter() -> AsyncIterator[None]:
    """Keep in-process and Redis rate limiters and email outbox clean between tests."""
    reset_fallback_rate_limiter()
    clear_test_email_outbox()
    with suppress(Exception):
        redis = get_redis_client()
        keys = await redis.keys("rl:*")
        if keys:
            await redis.delete(*keys)
    try:
        yield
    finally:
        reset_fallback_rate_limiter()
        with suppress(Exception):
            redis = get_redis_client()
            keys = await redis.keys("rl:*")
            if keys:
                await redis.delete(*keys)
        await close_redis_client()


@pytest.fixture
async def test_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Session factory connected to joddi_test (joddi_app) sized for concurrency FIT tests."""
    db_url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_APP_DB_URL)
    engine = create_async_engine(
        db_url,
        pool_pre_ping=True,
        pool_size=20,
        max_overflow=30,
    )
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    try:
        yield session_factory
    finally:
        await engine.dispose()


@pytest.fixture
async def client(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    """Provide an async HTTPX client wired to FastAPI backed by joddi_test (joddi_app role)."""
    get_settings.cache_clear()

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with test_session_factory() as session:
            yield session

    def _override_get_factory() -> async_sessionmaker[AsyncSession]:
        return test_session_factory

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_get_db
    app.dependency_overrides[get_db_session_factory] = _override_get_factory
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
            yield async_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
async def app_db_session(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """AsyncSession connected to joddi_test using the restricted joddi_app role."""
    async with test_session_factory() as session:
        yield session


@pytest.fixture
async def migrator_db_session() -> AsyncIterator[AsyncSession]:
    """AsyncSession connected to joddi_test using the joddi_migrator schema-owner role."""
    db_url = os.environ.get("TEST_DATABASE_MIGRATION_URL", DEFAULT_TEST_MIGRATOR_DB_URL)
    engine = create_async_engine(db_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    try:
        async with session_factory() as session:
            yield session
    finally:
        await engine.dispose()
