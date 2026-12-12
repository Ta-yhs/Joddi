"""FastAPI application factory for Joddi Lite."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from joddi.core.config import get_settings
from joddi.core.database import dispose_engine, get_session_factory
from joddi.core.errors import register_exception_handlers
from joddi.core.middleware import RequestIDMiddleware
from joddi.core.redis import close_redis_client
from joddi.modules.accounts.router import accounts_router
from joddi.modules.admin.router import admin_router
from joddi.modules.ai.provider import close_ai_provider
from joddi.modules.ai.router import ai_router
from joddi.modules.beneficiaries.router import beneficiaries_router
from joddi.modules.fx.router import fx_router
from joddi.modules.identity.router import auth_router, users_router
from joddi.modules.scheduled.router import scheduled_router
from joddi.modules.scheduled.service import run_scheduled_transfer_worker
from joddi.modules.system.router import router as system_router
from joddi.modules.transactions.router import transactions_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and graceful teardown of database, Redis pools, and scheduler."""
    settings = get_settings()
    worker_task: asyncio.Task[None] | None = None
    if settings.scheduler_enabled and settings.app_env != "test":
        worker_task = asyncio.create_task(
            run_scheduled_transfer_worker(
                get_session_factory(),
                poll_seconds=settings.scheduler_poll_seconds,
            )
        )
    try:
        yield
    finally:
        if worker_task is not None:
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task
        await close_ai_provider()
        await close_redis_client()
        await dispose_engine()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    app = FastAPI(
        title="Joddi Lite API",
        version="1.0.0",
        description=(
            "Simulated digital banking platform with double-entry ledger core "
            "and read-only multilingual AI finance assistant."
        ),
        openapi_url="/openapi.json" if settings.app_env != "production" else None,
        docs_url="/docs" if settings.app_env != "production" else None,
        redoc_url="/redoc" if settings.app_env != "production" else None,
        lifespan=lifespan,
    )

    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "X-Client-Type",
            "Idempotency-Key",
            "X-Request-ID",
            "X-Step-Up-Token",
            "X-MFA-Code",
        ],
    )

    register_exception_handlers(app)

    # Register domain routers
    app.include_router(system_router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(accounts_router)
    app.include_router(transactions_router)
    app.include_router(fx_router)
    app.include_router(beneficiaries_router)
    app.include_router(scheduled_router)
    app.include_router(ai_router)
    app.include_router(admin_router)

    return app


app = create_app()
