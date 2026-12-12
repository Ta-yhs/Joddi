"""Money-moving services (DEPOSIT, WITHDRAWAL, TRANSFER), retry logic, and history queries."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import status
from sqlalchemy import and_, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.config import get_settings
from joddi.core.enums import (
    AccountStatus,
    AuditResult,
    CurrencyCode,
    LedgerSide,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
)
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import (
    format_monetary_amount,
    get_currency_limits,
    vientiane_date_range_to_utc,
)
from joddi.core.pagination import PaginationMeta, decode_cursor, encode_cursor
from joddi.core.security import mask_account_number
from joddi.modules.accounts.models import Account
from joddi.modules.accounts.service import AccountService
from joddi.modules.audit.service import AuditService
from joddi.modules.fx.service import FxConversionQuote, FxService
from joddi.modules.holds_fees.service import AccountHoldService
from joddi.modules.identity.mfa import MfaService
from joddi.modules.identity.models import User
from joddi.modules.ledger.models import JournalEntry
from joddi.modules.ledger.service import LedgerPostingService, PostingLine
from joddi.modules.transactions.idempotency import (
    IdempotencyService,
    MoneyMovementResult,
    run_idempotent_with_retry,
)
from joddi.modules.transactions.models import Transaction
from joddi.modules.transactions.schemas import (
    DepositRequest,
    JournalSummaryResponse,
    PaginatedTransactions,
    TransactionDetailResponse,
    TransactionResponse,
    TransferRequest,
    WithdrawalRequest,
)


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


class TransactionService:
    """Orchestrates idempotent, deadlock-safe, double-entry money movements and history."""

    @classmethod
    async def _require_verified_email_if_enforced(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        if not get_settings().require_email_verification:
            return
        if user.email_verified_at is not None:
            return
        await cls._log_authz_denied(
            session_factory,
            user=user,
            target_type="user",
            target_id=str(user.id),
            reason="email_not_verified",
            request_id=request_id,
            source_ip=source_ip,
        )
        raise AppError(
            code=ErrorCode.EMAIL_NOT_VERIFIED,
            message=(
                "Verify your email address before performing outgoing withdrawals or transfers."
            ),
            status_code=status.HTTP_403_FORBIDDEN,
        )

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
        async def _record_failed_txn(exc: AppError) -> UUID | None:
            ctx = failed_ctx_provider() if failed_ctx_provider else None
            if ctx is None:
                return None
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
                return failed_txn_id

        return await run_idempotent_with_retry(
            session_factory,
            user_id=user.id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            request_id=request_id,
            posting_fn=posting_fn,
            on_app_error=_record_failed_txn,
        )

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
            failed_ctx = None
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
        step_up_token: str | None = None,
        mfa_code: str | None = None,
    ) -> MoneyMovementResult:
        amount = data.amount_decimal
        failed_ctx: _FailedTxnContext | None = None

        per_txn_max = get_currency_limits(data.currency_code).per_transaction_max
        if not await IdempotencyService.has_completed_replay(
            session_factory,
            user_id=user.id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        ):
            await cls._require_verified_email_if_enforced(
                session_factory,
                user=user,
                request_id=request_id,
                source_ip=source_ip,
            )
            if amount <= per_txn_max:
                await MfaService.require_step_up_if_needed(
                    session_factory,
                    user=user,
                    action="WITHDRAWAL",
                    amount=amount,
                    currency_code=data.currency_code,
                    step_up_token=step_up_token,
                    mfa_code=mfa_code,
                    request_id=request_id,
                    source_ip=source_ip,
                )

        async def _post(session: AsyncSession, idem_record_id: UUID) -> TransactionResponse:
            nonlocal failed_ctx
            failed_ctx = None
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

            held = await AccountHoldService.compute_held_balance(
                session, src.id, now=datetime.now(UTC)
            )
            available = src.ledger_balance - held
            if available < amount:
                raise AppError(
                    code=ErrorCode.INSUFFICIENT_FUNDS,
                    message="Source account does not have sufficient available balance.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "account_id": str(src.id),
                        "available_balance": format_monetary_amount(available, data.currency_code),
                        "held_balance": format_monetary_amount(held, data.currency_code),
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
        step_up_token: str | None = None,
        mfa_code: str | None = None,
        enforce_step_up: bool = True,
    ) -> MoneyMovementResult:
        amount = data.amount_decimal
        failed_ctx: _FailedTxnContext | None = None

        per_txn_max = get_currency_limits(data.currency_code).per_transaction_max
        if not await IdempotencyService.has_completed_replay(
            session_factory,
            user_id=user.id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        ):
            await cls._require_verified_email_if_enforced(
                session_factory,
                user=user,
                request_id=request_id,
                source_ip=source_ip,
            )
            if enforce_step_up and amount <= per_txn_max:
                await MfaService.require_step_up_if_needed(
                    session_factory,
                    user=user,
                    action="TRANSFER",
                    amount=amount,
                    currency_code=data.currency_code,
                    step_up_token=step_up_token,
                    mfa_code=mfa_code,
                    request_id=request_id,
                    source_ip=source_ip,
                )

        async def _post(session: AsyncSession, idem_record_id: UUID) -> TransactionResponse:
            nonlocal failed_ctx
            failed_ctx = None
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

            if src.currency_code != data.currency_code.value:
                raise AppError(
                    code=ErrorCode.CURRENCY_MISMATCH,
                    message="Transfer currency must match source account currency.",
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

            held = await AccountHoldService.compute_held_balance(
                session, src.id, now=datetime.now(UTC)
            )
            available = src.ledger_balance - held
            if available < amount:
                raise AppError(
                    code=ErrorCode.INSUFFICIENT_FUNDS,
                    message=(
                        "Source account does not have sufficient available balance "
                        "for this transfer."
                    ),
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    details={
                        "account_id": str(src.id),
                        "available_balance": format_monetary_amount(available, data.currency_code),
                        "held_balance": format_monetary_amount(held, data.currency_code),
                        "requested_amount": format_monetary_amount(amount, data.currency_code),
                        "currency_code": data.currency_code.value,
                    },
                )

            is_fx = src.currency_code != dest.currency_code
            fx_quote: FxConversionQuote | None = None
            dest_ccy = CurrencyCode(dest.currency_code)
            if is_fx:
                fx_quote = await FxService.compute_conversion(
                    session,
                    from_currency=data.currency_code,
                    to_currency=dest_ccy,
                    amount=amount,
                )
                if data.expected_rate is not None:
                    try:
                        expected_dec = Decimal(data.expected_rate.strip())
                    except Exception as exc:
                        raise AppError(
                            code=ErrorCode.VALIDATION_ERROR,
                            message="expected_rate must be a valid decimal.",
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        ) from exc
                    if not expected_dec.is_finite() or expected_dec <= 0:
                        raise AppError(
                            code=ErrorCode.VALIDATION_ERROR,
                            message="expected_rate must be a finite positive decimal.",
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        )
                    if abs(fx_quote.effective_rate - expected_dec) / expected_dec > Decimal(
                        "0.005"
                    ):
                        raise AppError(
                            code=ErrorCode.FX_RATE_SLIPPAGE,
                            message=(
                                "Exchange rate changed beyond allowed slippage tolerance. "
                                "Please refresh quote and confirm."
                            ),
                            status_code=status.HTTP_409_CONFLICT,
                            details={
                                "expected_rate": str(expected_dec),
                                "current_rate": format(fx_quote.effective_rate.normalize(), "f"),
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
                destination_amount=fx_quote.destination_amount if fx_quote else None,
                destination_currency_code=dest_ccy.value if fx_quote else None,
                exchange_rate_applied=fx_quote.effective_rate if fx_quote else None,
                exchange_rate_id=fx_quote.rate_id if fx_quote else None,
                category=data.category.value,
                initiated_by_user_id=user.id,
                memo=data.memo,
                completed_at=now,
            )
            session.add(txn)
            await session.flush()

            if fx_quote is not None:
                gl_fx_src = await LedgerPostingService.get_gl_account(
                    session, f"1100-{data.currency_code.value}"
                )
                gl_fx_dest = await LedgerPostingService.get_gl_account(
                    session, f"1100-{dest_ccy.value}"
                )
                posting_lines = [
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
                        gl_account_id=gl_fx_src.id,
                    ),
                    PostingLine(
                        side=LedgerSide.DEBIT,
                        amount=fx_quote.destination_amount,
                        currency_code=dest_ccy,
                        gl_account_id=gl_fx_dest.id,
                    ),
                    PostingLine(
                        side=LedgerSide.CREDIT,
                        amount=fx_quote.destination_amount,
                        currency_code=dest_ccy,
                        account_id=dest.id,
                    ),
                ]
                journal_desc = (
                    f"FX Transfer {mask_account_number(src.account_number)} "
                    f"({data.currency_code.value}) -> "
                    f"{mask_account_number(dest.account_number)} ({dest_ccy.value})"
                )
            else:
                posting_lines = [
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
                ]
                journal_desc = (
                    f"Transfer {mask_account_number(src.account_number)} -> "
                    f"{mask_account_number(dest.account_number)}"
                )

            await LedgerPostingService.post_journal(
                session,
                transaction_id=txn.id,
                description=journal_desc,
                lines=posting_lines,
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
            audit_details: dict[str, Any] = {
                "amount": resp.amount,
                "currency_code": resp.currency_code.value,
                "source_account_number": src.account_number,
                "destination_account_number": dest.account_number,
            }
            if fx_quote is not None and resp.destination_amount is not None:
                audit_details["destination_amount"] = resp.destination_amount
                audit_details["destination_currency_code"] = dest_ccy.value
                audit_details["exchange_rate_applied"] = resp.exchange_rate_applied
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
                details=audit_details,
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
            conditions.append(
                or_(
                    Transaction.currency_code == currency_code.value,
                    Transaction.destination_currency_code == currency_code.value,
                )
            )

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
