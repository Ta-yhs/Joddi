"""Money-moving services (DEPOSIT, WITHDRAWAL, TRANSFER), retry logic, and history queries."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import status
from sqlalchemy import and_, or_, select, tuple_
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from finora.core.enums import (
    AccountStatus,
    AuditResult,
    CurrencyCode,
    LedgerSide,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
)
from finora.core.errors import AppError, ErrorBody, ErrorCode, ErrorEnvelope
from finora.core.money import (
    format_monetary_amount,
    get_currency_limits,
    vientiane_date_range_to_utc,
)
from finora.core.pagination import PaginationMeta, decode_cursor, encode_cursor
from finora.core.security import mask_account_number
from finora.modules.accounts.models import Account
from finora.modules.accounts.service import AccountService
from finora.modules.audit.service import AuditService
from finora.modules.identity.models import User
from finora.modules.ledger.models import JournalEntry
from finora.modules.ledger.service import LedgerPostingService, PostingLine
from finora.modules.transactions.idempotency import IdempotencyService
from finora.modules.transactions.models import Transaction
from finora.modules.transactions.schemas import (
    DepositRequest,
    JournalSummaryResponse,
    PaginatedTransactions,
    TransactionDetailResponse,
    TransactionResponse,
    TransferRequest,
    WithdrawalRequest,
)

MAX_RETRY_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (0.02, 0.05, 0.12)
RETRYABLE_SQLSTATES = frozenset({"40P01", "40001"})


@dataclass(frozen=True)
class MoneyMovementResult:
    """Result of an idempotent money-moving operation (new or replayed)."""

    status_code: int
    body: dict[str, Any]
    replayed: bool = False


@dataclass(frozen=True)
class _FailedTxnContext:
    """Optional context enabling FAILED transaction persistence on business validation errors."""

    txn_type: TransactionType
    source_account_id: UUID | None
    destination_account_id: UUID | None
    amount: Decimal
    currency_code: CurrencyCode
    category: TransactionCategory
    memo: str | None


def _is_retryable_db_error(exc: DBAPIError) -> bool:
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate in RETRYABLE_SQLSTATES


def _build_error_snapshot(exc: AppError, request_id: UUID) -> dict[str, Any]:
    envelope = ErrorEnvelope(
        error=ErrorBody(code=exc.code.value, message=exc.message, details=exc.details),
        request_id=str(request_id),
        timestamp=datetime.now(UTC),
    )
    return envelope.model_dump(mode="json")


class TransactionService:
    """Orchestrates idempotent, deadlock-safe, double-entry money movements and history."""

    @staticmethod
    async def _log_authz_denied(
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        target_type: str,
        target_id: str,
        reason: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        async with session_factory() as audit_session:
            await AuditService.log_event(
                audit_session,
                actor_id=user.id,
                actor_role=user.role,
                action="AUTHZ_DENIED",
                target_type=target_type,
                target_id=target_id,
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": reason},
            )
            await audit_session.commit()

    @classmethod
    async def _run_idempotent_with_retry(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        idempotency_key: UUID,
        request_hash: str,
        request_id: UUID,
        posting_fn: Callable[[AsyncSession, UUID], Awaitable[TransactionResponse]],
        failed_ctx_provider: Callable[[], _FailedTxnContext | None] | None = None,
    ) -> MoneyMovementResult:
        claim = await IdempotencyService.claim_or_replay(
            session_factory,
            user_id=user.id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        if not claim.claimed:
            return MoneyMovementResult(
                status_code=claim.status_code or status.HTTP_201_CREATED,
                body=claim.response_body or {},
                replayed=True,
            )

        last_db_error: DBAPIError | None = None
        for attempt in range(MAX_RETRY_ATTEMPTS):
            try:
                async with session_factory() as session:
                    txn_response = await posting_fn(session, claim.record_id)
                    return MoneyMovementResult(
                        status_code=status.HTTP_201_CREATED,
                        body=txn_response.model_dump(mode="json"),
                        replayed=False,
                    )
            except DBAPIError as exc:
                if _is_retryable_db_error(exc) and attempt < MAX_RETRY_ATTEMPTS - 1:
                    last_db_error = exc
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS[attempt])
                    continue
                err_body = _build_error_snapshot(
                    AppError(
                        code=ErrorCode.INTERNAL_SERVER_ERROR,
                        message="Transaction could not be completed due to a database error.",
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
                err_body = _build_error_snapshot(exc, request_id)
                failed_txn_id: UUID | None = None
                ctx = failed_ctx_provider() if failed_ctx_provider else None
                if ctx is not None:
                    async with session_factory() as fail_session:
                        failed_txn = Transaction(
                            type=ctx.txn_type.value,
                            status=TransactionStatus.FAILED.value,
                            source_account_id=ctx.source_account_id,
                            destination_account_id=ctx.destination_account_id,
                            amount=ctx.amount,
                            currency_code=ctx.currency_code.value,
                            category=ctx.category.value,
                            initiated_by_user_id=user.id,
                            memo=ctx.memo,
                            failure_reason=f"{exc.code.value}: {exc.message}",
                        )
                        fail_session.add(failed_txn)
                        await fail_session.flush()
                        failed_txn_id = failed_txn.id
                        await fail_session.commit()

                await IdempotencyService.mark_failed(
                    session_factory,
                    record_id=claim.record_id,
                    status_code=exc.status_code,
                    response_body=err_body,
                    transaction_id=failed_txn_id,
                )
                raise
            except Exception:
                err_body = _build_error_snapshot(
                    AppError(
                        code=ErrorCode.INTERNAL_SERVER_ERROR,
                        message="An unexpected internal error occurred.",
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

        if last_db_error is not None:
            raise last_db_error
        raise RuntimeError("Unreachable retry loop exit.")

    @classmethod
    async def execute_deposit(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        data: DepositRequest,
        idempotency_key: UUID,
        request_hash: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> MoneyMovementResult:
        amount = data.amount_decimal
        failed_ctx: _FailedTxnContext | None = None

        async def _post(session: AsyncSession, idem_record_id: UUID) -> TransactionResponse:
            nonlocal failed_ctx
            locked = await LedgerPostingService.lock_accounts_in_order(
                session, [data.destination_account_id]
            )
            dest = locked.get(data.destination_account_id)
            if dest is None:
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Destination account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if dest.user_id != user.id:
                await cls._log_authz_denied(
                    session_factory,
                    user=user,
                    target_type="account",
                    target_id=str(data.destination_account_id),
                    reason="deposit_destination_not_owned",
                    request_id=request_id,
                    source_ip=source_ip,
                )
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Destination account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

            failed_ctx = _FailedTxnContext(
                txn_type=TransactionType.DEPOSIT,
                source_account_id=None,
                destination_account_id=dest.id,
                amount=amount,
                currency_code=data.currency_code,
                category=data.category,
                memo=data.memo,
            )

            if dest.currency_code != data.currency_code.value:
                raise AppError(
                    code=ErrorCode.CURRENCY_MISMATCH,
                    message="Deposit currency does not match destination account currency.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

            if dest.status == AccountStatus.CLOSED.value:
                raise AppError(
                    code=ErrorCode.ACCOUNT_INVALID_STATE,
                    message="Cannot deposit into a closed account.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            limits = get_currency_limits(data.currency_code)
            if amount > limits.simulated_deposit_max:
                raise AppError(
                    code=ErrorCode.LIMIT_EXCEEDED,
                    message="Deposit amount exceeds per-transaction simulated deposit limit.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "limit": format_monetary_amount(
                            limits.simulated_deposit_max, data.currency_code
                        ),
                        "currency_code": data.currency_code.value,
                    },
                )

            gl_1000 = await LedgerPostingService.get_gl_account(
                session, f"1000-{data.currency_code.value}"
            )
            now = datetime.now(UTC)
            txn = Transaction(
                type=TransactionType.DEPOSIT.value,
                status=TransactionStatus.COMPLETED.value,
                source_account_id=None,
                destination_account_id=dest.id,
                amount=amount,
                currency_code=data.currency_code.value,
                category=data.category.value,
                initiated_by_user_id=user.id,
                memo=data.memo,
                completed_at=now,
            )
            session.add(txn)
            await session.flush()

            await LedgerPostingService.post_journal(
                session,
                transaction_id=txn.id,
                description=f"Simulated deposit to {mask_account_number(dest.account_number)}",
                lines=[
                    PostingLine(
                        side=LedgerSide.DEBIT,
                        amount=amount,
                        currency_code=data.currency_code,
                        gl_account_id=gl_1000.id,
                    ),
                    PostingLine(
                        side=LedgerSide.CREDIT,
                        amount=amount,
                        currency_code=data.currency_code,
                        account_id=dest.id,
                    ),
                ],
                locked_accounts=locked,
            )

            resp = TransactionResponse.from_orm_transaction(txn)
            await IdempotencyService.mark_completed(
                session,
                record_id=idem_record_id,
                status_code=status.HTTP_201_CREATED,
                response_body=resp.model_dump(mode="json"),
                transaction_id=txn.id,
            )
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="DEPOSIT",
                target_type="transaction",
                target_id=str(txn.id),
                result=AuditResult.SUCCESS,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "amount": resp.amount,
                    "currency_code": resp.currency_code.value,
                    "destination_account_number": dest.account_number,
                },
            )
            await session.commit()
            return resp

        return await cls._run_idempotent_with_retry(
            session_factory,
            user=user,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            request_id=request_id,
            posting_fn=_post,
            failed_ctx_provider=lambda: failed_ctx,
        )

    @classmethod
    async def execute_withdrawal(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        data: WithdrawalRequest,
        idempotency_key: UUID,
        request_hash: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> MoneyMovementResult:
        amount = data.amount_decimal
        failed_ctx: _FailedTxnContext | None = None

        async def _post(session: AsyncSession, idem_record_id: UUID) -> TransactionResponse:
            nonlocal failed_ctx
            locked = await LedgerPostingService.lock_accounts_in_order(
                session, [data.source_account_id]
            )
            src = locked.get(data.source_account_id)
            if src is None:
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Source account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if src.user_id != user.id:
                await cls._log_authz_denied(
                    session_factory,
                    user=user,
                    target_type="account",
                    target_id=str(data.source_account_id),
                    reason="withdrawal_source_not_owned",
                    request_id=request_id,
                    source_ip=source_ip,
                )
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Source account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

            failed_ctx = _FailedTxnContext(
                txn_type=TransactionType.WITHDRAWAL,
                source_account_id=src.id,
                destination_account_id=None,
                amount=amount,
                currency_code=data.currency_code,
                category=data.category,
                memo=data.memo,
            )

            if src.currency_code != data.currency_code.value:
                raise AppError(
                    code=ErrorCode.CURRENCY_MISMATCH,
                    message="Withdrawal currency does not match source account currency.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

            if src.status != AccountStatus.ACTIVE.value:
                raise AppError(
                    code=ErrorCode.ACCOUNT_INVALID_STATE,
                    message="Source account must be ACTIVE to perform withdrawals.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            limits = get_currency_limits(data.currency_code)
            if amount > limits.per_transaction_max:
                raise AppError(
                    code=ErrorCode.LIMIT_EXCEEDED,
                    message="Amount exceeds per-transaction maximum limit.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "limit_type": "per_transaction_max",
                        "limit": format_monetary_amount(
                            limits.per_transaction_max, data.currency_code
                        ),
                        "currency_code": data.currency_code.value,
                    },
                )

            daily_used = await AccountService.compute_daily_outgoing_used(session, src.id)
            if daily_used + amount > limits.daily_outgoing_max:
                raise AppError(
                    code=ErrorCode.LIMIT_EXCEEDED,
                    message="Amount exceeds daily outgoing maximum limit.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "limit_type": "daily_outgoing_max",
                        "daily_used": format_monetary_amount(daily_used, data.currency_code),
                        "limit": format_monetary_amount(
                            limits.daily_outgoing_max, data.currency_code
                        ),
                        "currency_code": data.currency_code.value,
                    },
                )

            if src.ledger_balance < amount:
                raise AppError(
                    code=ErrorCode.INSUFFICIENT_FUNDS,
                    message="Source account does not have sufficient balance.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "account_id": str(src.id),
                        "available_balance": format_monetary_amount(
                            src.ledger_balance, data.currency_code
                        ),
                        "requested_amount": format_monetary_amount(amount, data.currency_code),
                        "currency_code": data.currency_code.value,
                    },
                )

            gl_1000 = await LedgerPostingService.get_gl_account(
                session, f"1000-{data.currency_code.value}"
            )
            now = datetime.now(UTC)
            txn = Transaction(
                type=TransactionType.WITHDRAWAL.value,
                status=TransactionStatus.COMPLETED.value,
                source_account_id=src.id,
                destination_account_id=None,
                amount=amount,
                currency_code=data.currency_code.value,
                category=data.category.value,
                initiated_by_user_id=user.id,
                memo=data.memo,
                completed_at=now,
            )
            session.add(txn)
            await session.flush()

            await LedgerPostingService.post_journal(
                session,
                transaction_id=txn.id,
                description=f"Simulated withdrawal from {mask_account_number(src.account_number)}",
                lines=[
                    PostingLine(
                        side=LedgerSide.DEBIT,
                        amount=amount,
                        currency_code=data.currency_code,
                        account_id=src.id,
                    ),
                    PostingLine(
                        side=LedgerSide.CREDIT,
                        amount=amount,
                        currency_code=data.currency_code,
                        gl_account_id=gl_1000.id,
                    ),
                ],
                locked_accounts=locked,
            )

            resp = TransactionResponse.from_orm_transaction(txn)
            await IdempotencyService.mark_completed(
                session,
                record_id=idem_record_id,
                status_code=status.HTTP_201_CREATED,
                response_body=resp.model_dump(mode="json"),
                transaction_id=txn.id,
            )
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="WITHDRAWAL",
                target_type="transaction",
                target_id=str(txn.id),
                result=AuditResult.SUCCESS,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "amount": resp.amount,
                    "currency_code": resp.currency_code.value,
                    "source_account_number": src.account_number,
                },
            )
            await session.commit()
            return resp

        return await cls._run_idempotent_with_retry(
            session_factory,
            user=user,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            request_id=request_id,
            posting_fn=_post,
            failed_ctx_provider=lambda: failed_ctx,
        )

    @classmethod
    async def execute_transfer(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        data: TransferRequest,
        idempotency_key: UUID,
        request_hash: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> MoneyMovementResult:
        amount = data.amount_decimal
        failed_ctx: _FailedTxnContext | None = None

        async def _post(session: AsyncSession, idem_record_id: UUID) -> TransactionResponse:
            nonlocal failed_ctx
            dest_id = (
                await session.execute(
                    select(Account.id).where(
                        Account.account_number == data.destination_account_number.strip()
                    )
                )
            ).scalar_one_or_none()
            if dest_id is None:
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Destination account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

            if data.source_account_id == dest_id:
                raise AppError(
                    code=ErrorCode.SAME_ACCOUNT_TRANSFER,
                    message="Source and destination accounts must be different.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

            # CON-1 & CON-2: Lock both accounts in ascending account.id order
            locked = await LedgerPostingService.lock_accounts_in_order(
                session, [data.source_account_id, dest_id]
            )
            src = locked.get(data.source_account_id)
            dest = locked.get(dest_id)

            if src is None:
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Source account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if src.user_id != user.id:
                await cls._log_authz_denied(
                    session_factory,
                    user=user,
                    target_type="account",
                    target_id=str(data.source_account_id),
                    reason="transfer_source_not_owned",
                    request_id=request_id,
                    source_ip=source_ip,
                )
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Source account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if dest is None:
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Destination account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

            failed_ctx = _FailedTxnContext(
                txn_type=TransactionType.TRANSFER,
                source_account_id=src.id,
                destination_account_id=dest.id,
                amount=amount,
                currency_code=data.currency_code,
                category=data.category,
                memo=data.memo,
            )

            if (
                src.currency_code != data.currency_code.value
                or dest.currency_code != data.currency_code.value
            ):
                raise AppError(
                    code=ErrorCode.CURRENCY_MISMATCH,
                    message="Cross-currency transfers are not supported in Finora Lite.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "source_currency": src.currency_code,
                        "destination_currency": dest.currency_code,
                        "requested_currency": data.currency_code.value,
                    },
                )

            if src.status != AccountStatus.ACTIVE.value:
                raise AppError(
                    code=ErrorCode.ACCOUNT_INVALID_STATE,
                    message="Source account must be ACTIVE to initiate transfers.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            if dest.status == AccountStatus.CLOSED.value:
                raise AppError(
                    code=ErrorCode.ACCOUNT_INVALID_STATE,
                    message="Cannot transfer to a closed destination account.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            limits = get_currency_limits(data.currency_code)
            if amount > limits.per_transaction_max:
                raise AppError(
                    code=ErrorCode.LIMIT_EXCEEDED,
                    message="Transfer amount exceeds per-transaction maximum limit.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "limit_type": "per_transaction_max",
                        "limit": format_monetary_amount(
                            limits.per_transaction_max, data.currency_code
                        ),
                        "currency_code": data.currency_code.value,
                    },
                )

            daily_used = await AccountService.compute_daily_outgoing_used(session, src.id)
            if daily_used + amount > limits.daily_outgoing_max:
                raise AppError(
                    code=ErrorCode.LIMIT_EXCEEDED,
                    message="Transfer amount exceeds daily outgoing maximum limit.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "limit_type": "daily_outgoing_max",
                        "daily_used": format_monetary_amount(daily_used, data.currency_code),
                        "limit": format_monetary_amount(
                            limits.daily_outgoing_max, data.currency_code
                        ),
                        "currency_code": data.currency_code.value,
                    },
                )

            if src.ledger_balance < amount:
                raise AppError(
                    code=ErrorCode.INSUFFICIENT_FUNDS,
                    message="Source account does not have sufficient balance for this transfer.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "account_id": str(src.id),
                        "available_balance": format_monetary_amount(
                            src.ledger_balance, data.currency_code
                        ),
                        "requested_amount": format_monetary_amount(amount, data.currency_code),
                        "currency_code": data.currency_code.value,
                    },
                )

            now = datetime.now(UTC)
            txn = Transaction(
                type=TransactionType.TRANSFER.value,
                status=TransactionStatus.COMPLETED.value,
                source_account_id=src.id,
                destination_account_id=dest.id,
                amount=amount,
                currency_code=data.currency_code.value,
                category=data.category.value,
                initiated_by_user_id=user.id,
                memo=data.memo,
                completed_at=now,
            )
            session.add(txn)
            await session.flush()

            await LedgerPostingService.post_journal(
                session,
                transaction_id=txn.id,
                description=(
                    f"Transfer {mask_account_number(src.account_number)} -> "
                    f"{mask_account_number(dest.account_number)}"
                ),
                lines=[
                    PostingLine(
                        side=LedgerSide.DEBIT,
                        amount=amount,
                        currency_code=data.currency_code,
                        account_id=src.id,
                    ),
                    PostingLine(
                        side=LedgerSide.CREDIT,
                        amount=amount,
                        currency_code=data.currency_code,
                        account_id=dest.id,
                    ),
                ],
                locked_accounts=locked,
            )

            resp = TransactionResponse.from_orm_transaction(txn)
            await IdempotencyService.mark_completed(
                session,
                record_id=idem_record_id,
                status_code=status.HTTP_201_CREATED,
                response_body=resp.model_dump(mode="json"),
                transaction_id=txn.id,
            )
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="TRANSFER",
                target_type="transaction",
                target_id=str(txn.id),
                result=AuditResult.SUCCESS,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "amount": resp.amount,
                    "currency_code": resp.currency_code.value,
                    "source_account_number": src.account_number,
                    "destination_account_number": dest.account_number,
                },
            )
            await session.commit()
            return resp

        return await cls._run_idempotent_with_retry(
            session_factory,
            user=user,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            request_id=request_id,
            posting_fn=_post,
            failed_ctx_provider=lambda: failed_ctx,
        )

    @staticmethod
    async def list_transactions(
        session: AsyncSession,
        *,
        user: User,
        request_id: UUID,
        source_ip: str | None,
        account_id: UUID | None = None,
        txn_type: TransactionType | None = None,
        txn_status: TransactionStatus | None = None,
        category: TransactionCategory | None = None,
        currency_code: CurrencyCode | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> PaginatedTransactions:
        own_ids = list(
            (await session.execute(select(Account.id).where(Account.user_id == user.id)))
            .scalars()
            .all()
        )

        if account_id is not None:
            if account_id not in own_ids:
                # Verify ownership to prevent IDOR (RBAC-2)
                await AccountService.get_owned_account_or_404(
                    session,
                    user=user,
                    account_id=account_id,
                    request_id=request_id,
                    source_ip=source_ip,
                )
            scope_filter = or_(
                Transaction.source_account_id == account_id,
                Transaction.destination_account_id == account_id,
            )
        else:
            if not own_ids:
                return PaginatedTransactions(
                    items=[],
                    pagination=PaginationMeta(limit=limit, next_cursor=None, has_more=False),
                )
            scope_filter = or_(
                Transaction.source_account_id.in_(own_ids),
                Transaction.destination_account_id.in_(own_ids),
            )

        conditions: list[Any] = [scope_filter]
        if txn_type is not None:
            conditions.append(Transaction.type == txn_type.value)
        if txn_status is not None:
            conditions.append(Transaction.status == txn_status.value)
        if category is not None:
            conditions.append(Transaction.category == category.value)
        if currency_code is not None:
            conditions.append(Transaction.currency_code == currency_code.value)

        start_utc, end_utc = vientiane_date_range_to_utc(from_date, to_date)
        if start_utc is not None:
            conditions.append(Transaction.created_at >= start_utc)
        if end_utc is not None:
            conditions.append(Transaction.created_at < end_utc)

        if cursor is not None:
            cursor_created_at, cursor_id = decode_cursor(cursor)
            conditions.append(
                tuple_(Transaction.created_at, Transaction.id) < (cursor_created_at, cursor_id)
            )

        stmt = (
            select(Transaction)
            .where(and_(*conditions))
            .order_by(Transaction.created_at.desc(), Transaction.id.desc())
            .limit(limit + 1)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        next_cursor = (
            encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
            if has_more and page_rows
            else None
        )

        return PaginatedTransactions(
            items=[TransactionResponse.from_orm_transaction(t) for t in page_rows],
            pagination=PaginationMeta(
                limit=limit,
                next_cursor=next_cursor,
                has_more=has_more,
            ),
        )

    @staticmethod
    async def get_transaction_detail(
        session: AsyncSession,
        *,
        user: User,
        transaction_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> TransactionDetailResponse:
        txn = (
            await session.execute(select(Transaction).where(Transaction.id == transaction_id))
        ).scalar_one_or_none()
        if txn is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Transaction not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        involved_ids = [
            acc_id
            for acc_id in (txn.source_account_id, txn.destination_account_id)
            if acc_id is not None
        ]
        accounts_map: dict[UUID, Account] = {}
        if involved_ids:
            acc_rows = (
                await session.execute(select(Account).where(Account.id.in_(involved_ids)))
            ).scalars()
            accounts_map = {a.id: a for a in acc_rows}

        is_owner = any(a.user_id == user.id for a in accounts_map.values())
        if not is_owner:
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="AUTHZ_DENIED",
                target_type="transaction",
                target_id=str(transaction_id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "transaction_ownership_mismatch"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Transaction not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        journal = (
            await session.execute(select(JournalEntry).where(JournalEntry.transaction_id == txn.id))
        ).scalar_one_or_none()

        reversal_id = (
            await session.execute(
                select(Transaction.id).where(Transaction.reversed_transaction_id == txn.id)
            )
        ).scalar_one_or_none()

        src_acc = accounts_map.get(txn.source_account_id) if txn.source_account_id else None
        dst_acc = (
            accounts_map.get(txn.destination_account_id) if txn.destination_account_id else None
        )

        base = TransactionResponse.from_orm_transaction(txn)
        return TransactionDetailResponse(
            **base.model_dump(),
            source_account_number_masked=(
                mask_account_number(src_acc.account_number) if src_acc else None
            ),
            destination_account_number_masked=(
                mask_account_number(dst_acc.account_number) if dst_acc else None
            ),
            reversal_transaction_id=reversal_id,
            journal_entry=(
                JournalSummaryResponse(id=journal.id, posted_at=journal.posted_at)
                if journal is not None
                else None
            ),
        )
