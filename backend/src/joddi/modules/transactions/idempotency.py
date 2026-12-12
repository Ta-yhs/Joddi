"""PostgreSQL-backed Idempotency-Key management (IDEM-1 through IDEM-5)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import status
from pydantic import BaseModel
from sqlalchemy import CursorResult, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.enums import IdempotencyStatus
from joddi.core.errors import AppError, ErrorBody, ErrorCode, ErrorEnvelope
from joddi.modules.transactions.models import IdempotencyKey

IDEMPOTENCY_TTL = timedelta(hours=72)
IN_FLIGHT_STALE_AFTER = timedelta(minutes=2)
MAX_RETRY_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (0.02, 0.05, 0.12)
RETRYABLE_SQLSTATES = frozenset({"40P01", "40001"})
_ACTIVE_CLAIM_AT: ContextVar[datetime | None] = ContextVar("joddi_active_claim_at", default=None)


@dataclass(frozen=True)
class IdempotencyClaimResult:
    """Result of attempting to claim an Idempotency-Key."""

    claimed: bool
    record_id: UUID
    claimed_at: datetime | None = None
    status_code: int | None = None
    response_body: dict[str, Any] | None = None


@dataclass(frozen=True)
class MoneyMovementResult:
    """Result of an idempotent money-moving operation (new or replayed)."""

    status_code: int
    body: dict[str, Any]
    replayed: bool = False


def is_retryable_db_error(exc: DBAPIError) -> bool:
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate in RETRYABLE_SQLSTATES


def build_error_snapshot(exc: AppError, request_id: UUID) -> dict[str, Any]:
    envelope = ErrorEnvelope(
        error=ErrorBody(code=exc.code.value, message=exc.message, details=exc.details),
        request_id=str(request_id),
        timestamp=datetime.now(UTC),
    )
    return envelope.model_dump(mode="json")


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
    async def has_completed_replay(
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user_id: UUID,
        idempotency_key: UUID,
        request_hash: str,
    ) -> bool:
        """Return True only if an identical unexpired request already completed for this key."""
        now = datetime.now(UTC)
        async with session_factory() as session:
            existing = (
                await session.execute(
                    select(
                        IdempotencyKey.status,
                        IdempotencyKey.request_hash,
                        IdempotencyKey.expires_at,
                    ).where(
                        IdempotencyKey.user_id == user_id,
                        IdempotencyKey.idempotency_key == idempotency_key,
                    )
                )
            ).first()
            return bool(
                existing is not None
                and existing[0] == IdempotencyStatus.COMPLETED.value
                and existing[1] == request_hash
                and existing[2] > now
            )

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
                    created_at=now,
                    expires_at=now + IDEMPOTENCY_TTL,
                )
                .on_conflict_do_nothing(index_elements=["user_id", "idempotency_key"])
                .returning(IdempotencyKey.id)
            )
            inserted_id = (await session.execute(insert_stmt)).scalar_one_or_none()
            if inserted_id is not None:
                await session.commit()
                return IdempotencyClaimResult(claimed=True, record_id=inserted_id, claimed_at=now)

            existing = (
                await session.execute(
                    select(IdempotencyKey)
                    .where(
                        IdempotencyKey.user_id == user_id,
                        IdempotencyKey.idempotency_key == idempotency_key,
                    )
                    .with_for_update()
                )
            ).scalar_one()

            # Reclaim expired keys, stale IN_FLIGHT keys, or transient 5xx failures.
            is_expired = existing.expires_at <= now
            is_stale_in_flight = (
                existing.status == IdempotencyStatus.IN_FLIGHT.value
                and existing.created_at <= now - IN_FLIGHT_STALE_AFTER
            )
            is_retryable_5xx = (
                existing.status == IdempotencyStatus.FAILED.value
                and (existing.response_status_code or 0) >= status.HTTP_500_INTERNAL_SERVER_ERROR
            )
            if is_expired:
                existing.request_hash = request_hash
                existing.status = IdempotencyStatus.IN_FLIGHT.value
                existing.response_status_code = None
                existing.response_body = None
                existing.transaction_id = None
                existing.created_at = now
                existing.expires_at = now + IDEMPOTENCY_TTL
                await session.commit()
                return IdempotencyClaimResult(claimed=True, record_id=existing.id, claimed_at=now)

            if existing.request_hash != request_hash:
                raise AppError(
                    code=ErrorCode.IDEMPOTENCY_PAYLOAD_MISMATCH,
                    message="Idempotency-Key was already used with a different request payload.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

            if is_stale_in_flight or is_retryable_5xx:
                existing.status = IdempotencyStatus.IN_FLIGHT.value
                existing.response_status_code = None
                existing.response_body = None
                existing.transaction_id = None
                existing.created_at = now
                existing.expires_at = now + IDEMPOTENCY_TTL
                await session.commit()
                return IdempotencyClaimResult(claimed=True, record_id=existing.id, claimed_at=now)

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
        transaction_id: UUID | None = None,
    ) -> None:
        """Persist COMPLETED snapshot inside the same ACID database transaction as posting."""
        stmt = update(IdempotencyKey).where(
            IdempotencyKey.id == record_id,
            IdempotencyKey.status == IdempotencyStatus.IN_FLIGHT.value,
        )
        expected_claimed_at = _ACTIVE_CLAIM_AT.get()
        if expected_claimed_at is not None:
            stmt = stmt.where(IdempotencyKey.created_at == expected_claimed_at)
        res = await session.execute(
            stmt.values(
                status=IdempotencyStatus.COMPLETED.value,
                response_status_code=status_code,
                response_body=response_body,
                transaction_id=transaction_id,
            )
        )
        rowcount = res.rowcount if isinstance(res, CursorResult) else 0
        if rowcount != 1:
            raise AppError(
                code=ErrorCode.IDEMPOTENCY_IN_FLIGHT,
                message="Idempotency claim expired or was superseded; please retry.",
                status_code=status.HTTP_409_CONFLICT,
                headers={"Retry-After": "1"},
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


async def run_idempotent_with_retry(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    idempotency_key: UUID,
    request_hash: str,
    request_id: UUID,
    posting_fn: Callable[[AsyncSession, UUID], Awaitable[BaseModel]],
    success_status_code: int = status.HTTP_201_CREATED,
    on_app_error: Callable[[AppError], Awaitable[UUID | None]] | None = None,
    db_error_message: str = "Transaction could not be completed due to a database error.",
    unexpected_error_message: str = "An unexpected internal error occurred.",
) -> MoneyMovementResult:
    """Claim an idempotency key and execute posting_fn with deadlock/serialization retries."""
    claim = await IdempotencyService.claim_or_replay(
        session_factory,
        user_id=user_id,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    if not claim.claimed:
        return MoneyMovementResult(
            status_code=claim.status_code or success_status_code,
            body=claim.response_body or {},
            replayed=True,
        )

    last_db_error: DBAPIError | None = None
    claim_token = _ACTIVE_CLAIM_AT.set(claim.claimed_at)
    try:
        for attempt in range(MAX_RETRY_ATTEMPTS):
            try:
                async with session_factory() as session:
                    result_model = await posting_fn(session, claim.record_id)
                    return MoneyMovementResult(
                        status_code=success_status_code,
                        body=result_model.model_dump(mode="json"),
                        replayed=False,
                    )
            except DBAPIError as exc:
                if is_retryable_db_error(exc) and attempt < MAX_RETRY_ATTEMPTS - 1:
                    last_db_error = exc
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS[attempt])
                    continue
                err_body = build_error_snapshot(
                    AppError(
                        code=ErrorCode.INTERNAL_SERVER_ERROR,
                        message=db_error_message,
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    ),
                    request_id,
                )
                await IdempotencyService.mark_failed(
                    session_factory,
                    record_id=claim.record_id,
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    response_body=err_body,
                )
                raise
            except AppError as exc:
                err_body = build_error_snapshot(exc, request_id)
                failed_txn_id = await on_app_error(exc) if on_app_error else None
                await IdempotencyService.mark_failed(
                    session_factory,
                    record_id=claim.record_id,
                    status_code=exc.status_code,
                    response_body=err_body,
                    transaction_id=failed_txn_id,
                )
                raise
            except Exception:
                err_body = build_error_snapshot(
                    AppError(
                        code=ErrorCode.INTERNAL_SERVER_ERROR,
                        message=unexpected_error_message,
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    ),
                    request_id,
                )
                await IdempotencyService.mark_failed(
                    session_factory,
                    record_id=claim.record_id,
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    response_body=err_body,
                )
                raise
    finally:
        _ACTIVE_CLAIM_AT.reset(claim_token)

    if last_db_error is not None:
        raise last_db_error
    raise RuntimeError("Unreachable retry loop exit.")
