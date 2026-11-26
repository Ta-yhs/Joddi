"""Liveness (/health) and readiness (/ready) probes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel

from finora.core.database import check_database_health
from finora.core.errors import AppError, ErrorCode
from finora.core.redis import check_redis_health

router = APIRouter(tags=["System"])


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded"]
    database: Literal["up", "down"]
    redis: Literal["up", "down"]


@router.get("/health", response_model=HealthResponse, operation_id="healthCheck")
async def health_check() -> HealthResponse:
    """Process liveness probe."""
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadinessResponse, operation_id="readinessCheck")
async def readiness_check() -> ReadinessResponse:
    """Readiness probe verifying PostgreSQL connectivity (Redis is non-fatal)."""
    db_ok = await check_database_health()
    redis_ok = await check_redis_health()

    if not db_ok:
        raise AppError(
            code=ErrorCode.INTERNAL_SERVER_ERROR,
            message="Database connectivity check failed.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            details={"database": "down", "redis": "up" if redis_ok else "down"},
        )

    return ReadinessResponse(
        status="ready" if redis_ok else "degraded",
        database="up",
        redis="up" if redis_ok else "down",
    )
