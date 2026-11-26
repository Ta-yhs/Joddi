"""PostgreSQL-backed Idempotency-Key management (IDEM-1 through IDEM-5)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from finora.core.enums import IdempotencyStatus
from finora.core.errors import AppError, ErrorCode
from finora.modules.transactions.models import IdempotencyKey

IDEMPOTENCY_TTL = timedelta(hours=72)


@dataclass(frozen=True)
class IdempotencyClaimResult:
    """Result of attempting to claim an Idempotency-Key."""

    claimed: bool
    record_id: UUID
    status_code: int | None = None
    response_body: dict[str, Any] | None = None


def parse_idempotency_key(raw_header: str | None) -> UUID:
    """Validate required Idempotency-Key header as UUID (IDEM-1)."""
    if not raw_header:
        raise AppError(
            code=ErrorCode.INVALID_REQUEST,
            message="Idempotency-Key header is required.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    try:
        return UUID(raw_header.strip())
    except ValueError as exc:
        raise AppError(
            code=ErrorCode.INVALID_REQUEST,
            message="Idempotency-Key header must be a valid UUID.",
            status_code=status.HTTP_400_BAD_REQUEST,
        ) from exc


def compute_request_hash(method: str, path: str, payload: dict[str, Any]) -> str:
    """Compute canonical SHA-256 hash over method, path, and JSON payload."""
    canonical = json.dumps(
        {"method": method.upper(), "path": path, "body": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyService:
    """Manages PostgreSQL idempotency_keys records across short claim TX and ACID posting TX."""

    @staticmethod
    async def claim_or_replay(
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user_id: UUID,
        idempotency_key: UUID,
        request_hash: str,
    ) -> IdempotencyClaimResult:
        """Atomically claim a new key as IN_FLIGHT or return cached replay / raise 409 / 422."""
        now = datetime.now(UTC)
        async with session_factory() as session:
            insert_stmt = (
                pg_insert(IdempotencyKey)
                .values(
                    user_id=user_id,
                    idempotency_key=idempotency_key,
                    request_hash=request_hash,
                    status=IdempotencyStatus.IN_FLIGHT.value,
                    expires_at=now + IDEMPOTENCY_TTL,
                )
                .on_conflict_do_nothing(index_elements=["user_id", "idempotency_key"])
                .returning(IdempotencyKey.id)
            )
            inserted_id = (await session.execute(insert_stmt)).scalar_one_or_none()
            if inserted_id is not None:
                await session.commit()
                return IdempotencyClaimResult(claimed=True, record_id=inserted_id)

            existing = (
                await session.execute(
                    select(IdempotencyKey).where(
                        IdempotencyKey.user_id == user_id,
                        IdempotencyKey.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one()

            if existing.request_hash != request_hash:
                raise AppError(
                    code=ErrorCode.IDEMPOTENCY_PAYLOAD_MISMATCH,
                    message="Idempotency-Key was already used with a different request payload.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

            if existing.status == IdempotencyStatus.IN_FLIGHT.value:
                raise AppError(
                    code=ErrorCode.IDEMPOTENCY_IN_FLIGHT,
                    message="A request with this Idempotency-Key is currently in progress.",
                    status_code=status.HTTP_409_CONFLICT,
                    headers={"Retry-After": "1"},
                )

            return IdempotencyClaimResult(
                claimed=False,
                record_id=existing.id,
                status_code=existing.response_status_code or status.HTTP_200_OK,
                response_body=existing.response_body or {},
            )

    @staticmethod
    async def mark_completed(
        session: AsyncSession,
        *,
        record_id: UUID,
        status_code: int,
        response_body: dict[str, Any],
        transaction_id: UUID,
    ) -> None:
        """Persist COMPLETED snapshot inside the same ACID database transaction as posting."""
        await session.execute(
            update(IdempotencyKey)
            .where(IdempotencyKey.id == record_id)
            .values(
                status=IdempotencyStatus.COMPLETED.value,
                response_status_code=status_code,
                response_body=response_body,
                transaction_id=transaction_id,
            )
        )

    @staticmethod
    async def mark_failed(
        session_factory: async_sessionmaker[AsyncSession],
        *,
        record_id: UUID,
        status_code: int,
        response_body: dict[str, Any],
        transaction_id: UUID | None = None,
    ) -> None:
        """Persist FAILED snapshot in a fresh short transaction after posting rollback."""
        async with session_factory() as session:
            await session.execute(
                update(IdempotencyKey)
                .where(IdempotencyKey.id == record_id)
                .values(
                    status=IdempotencyStatus.FAILED.value,
                    response_status_code=status_code,
                    response_body=response_body,
                    transaction_id=transaction_id,
                )
            )
            await session.commit()
