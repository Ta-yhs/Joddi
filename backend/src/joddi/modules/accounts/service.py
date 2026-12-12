"""Customer account lifecycle, check-digit generation, daily limit queries, and lookup."""

from __future__ import annotations

import secrets
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import (
    AccountStatus,
    AuditResult,
    CurrencyCode,
    TransactionStatus,
    TransactionType,
)
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import (
    format_monetary_amount,
    get_currency_limits,
    vientiane_day_bounds_utc,
)
from joddi.modules.accounts.models import Account
from joddi.modules.accounts.schemas import (
    AccountDetailResponse,
    AccountLimitsResponse,
    AccountListResponse,
    AccountLookupResponse,
    AccountResponse,
)
from joddi.modules.audit.service import AuditService
from joddi.modules.holds_fees.service import AccountHoldService
from joddi.modules.identity.models import User
from joddi.modules.ledger.service import LedgerPostingService
from joddi.modules.transactions.models import Transaction

MAX_OPEN_ACCOUNTS_PER_CUSTOMER = 5

_CURRENCY_PREFIX: dict[CurrencyCode, str] = {
    CurrencyCode.LAK: "10",
    CurrencyCode.THB: "20",
    CurrencyCode.USD: "30",
}


def _compute_luhn_check_digit(payload: str) -> str:
    """Compute standard Luhn check digit for numeric string payload."""
    digits = [int(ch) for ch in payload]
    total = 0
    # Process from rightmost payload digit (doubles alternate digits before check digit).
    for idx, digit in enumerate(reversed(digits)):
        if idx % 2 == 0:
            doubled = digit * 2
            total += doubled - 9 if doubled > 9 else doubled
        else:
            total += digit
    return str((10 - (total % 10)) % 10)


def verify_luhn_check_digit(account_number: str) -> bool:
    """Verify that a numeric account number passes Luhn check-digit validation."""
    if not account_number.isdigit() or len(account_number) < 2:
        return False
    return _compute_luhn_check_digit(account_number[:-1]) == account_number[-1]


def generate_account_number(currency: CurrencyCode) -> str:
    """Generate a 10-digit currency-prefixed account number with a Luhn check digit."""
    prefix = _CURRENCY_PREFIX[currency]
    body = f"{secrets.randbelow(10_000_000):07d}"
    base = f"{prefix}{body}"
    return f"{base}{_compute_luhn_check_digit(base)}"


def mask_recipient_display_name(display_name: str) -> str:
    """Mask recipient display name for transfer confirmation (e.g. 'Somchai P.')."""
    parts = display_name.strip().split()
    if len(parts) >= 2:
        return f"{parts[0]} {parts[-1][0]}."
    if len(parts) == 1 and len(parts[0]) > 2:
        return f"{parts[0][:2]}***"
    return display_name.strip()


class AccountService:
    """Domain service owning customer account creation, listing, detail, closure, and lookup."""

    @staticmethod
    async def compute_daily_outgoing_used(session: AsyncSession, account_id: UUID) -> Decimal:
        """Sum COMPLETED outgoing WITHDRAWAL and TRANSFER amounts in Asia/Vientiane today."""
        day_start_utc, day_end_utc = vientiane_day_bounds_utc()
        outgoing_types = (TransactionType.WITHDRAWAL.value, TransactionType.TRANSFER.value)
        result = await session.execute(
            select(func.coalesce(func.sum(Transaction.amount), Decimal("0"))).where(
                Transaction.source_account_id == account_id,
                Transaction.status == TransactionStatus.COMPLETED.value,
                Transaction.type.in_(outgoing_types),
                Transaction.completed_at >= day_start_utc,
                Transaction.completed_at < day_end_utc,
            )
        )
        total: Decimal = result.scalar_one() or Decimal("0")
        return total

    @staticmethod
    async def create_account(
        session: AsyncSession,
        *,
        user: User,
        currency_code: CurrencyCode,
        request_id: UUID,
        source_ip: str | None,
    ) -> Account:
        # Lock user row to serialize concurrent account opens against the 5-account cap
        await session.execute(select(User.id).where(User.id == user.id).with_for_update())

        open_statuses = (AccountStatus.ACTIVE.value, AccountStatus.FROZEN.value)
        open_count_raw = (
            await session.execute(
                select(func.count(Account.id)).where(
                    Account.user_id == user.id,
                    Account.status.in_(open_statuses),
                )
            )
        ).scalar_one()
        if int(open_count_raw or 0) >= MAX_OPEN_ACCOUNTS_PER_CUSTOMER:
            raise AppError(
                code=ErrorCode.MAX_ACCOUNTS_REACHED,
                message=(
                    f"Customers may hold at most {MAX_OPEN_ACCOUNTS_PER_CUSTOMER} open accounts."
                ),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                details={"max_open_accounts": MAX_OPEN_ACCOUNTS_PER_CUSTOMER},
            )

        parent_gl = await LedgerPostingService.get_gl_account(
            session, f"2000-{currency_code.value}"
        )

        created_account: Account | None = None
        for _ in range(5):
            account = Account(
                user_id=user.id,
                parent_gl_account_id=parent_gl.id,
                account_number=generate_account_number(currency_code),
                currency_code=currency_code.value,
                status=AccountStatus.ACTIVE.value,
                ledger_balance=Decimal("0.0000"),
            )
            try:
                async with session.begin_nested():
                    session.add(account)
                    await session.flush()
                created_account = account
                break
            except IntegrityError:
                continue

        if created_account is None:
            raise AppError(
                code=ErrorCode.INTERNAL_SERVER_ERROR,
                message="Could not generate a unique account number.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="ACCOUNT_OPEN",
            target_type="account",
            target_id=str(created_account.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "currency_code": created_account.currency_code,
                "account_number": created_account.account_number,
            },
        )
        await session.commit()
        return created_account

    @staticmethod
    async def list_accounts(
        session: AsyncSession,
        *,
        user: User,
        status_filter: AccountStatus | None = None,
        currency_filter: CurrencyCode | None = None,
    ) -> AccountListResponse:
        stmt = (
            select(Account)
            .where(Account.user_id == user.id)
            .order_by(Account.created_at.asc(), Account.id.asc())
        )
        if status_filter is not None:
            stmt = stmt.where(Account.status == status_filter.value)
        if currency_filter is not None:
            stmt = stmt.where(Account.currency_code == currency_filter.value)

        accounts = list((await session.execute(stmt)).scalars().all())
        held_by_account = await AccountHoldService.compute_held_balances(
            session, [acc.id for acc in accounts]
        )

        totals_raw: dict[CurrencyCode, Decimal] = defaultdict(lambda: Decimal("0"))
        for acc in accounts:
            ccy = CurrencyCode(acc.currency_code)
            totals_raw[ccy] += acc.ledger_balance

        totals_by_currency = {
            ccy.value: format_monetary_amount(total, ccy) for ccy, total in totals_raw.items()
        }
        return AccountListResponse(
            accounts=[
                AccountResponse.from_orm_account(
                    acc, held_balance=held_by_account.get(acc.id, Decimal("0"))
                )
                for acc in accounts
            ],
            totals_by_currency=totals_by_currency,
            simulated=True,
        )

    @staticmethod
    async def get_owned_account_or_404(
        session: AsyncSession,
        *,
        user: User,
        account_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> Account:
        account = (
            await session.execute(select(Account).where(Account.id == account_id))
        ).scalar_one_or_none()
        if account is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Account not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if account.user_id != user.id:
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="AUTHZ_DENIED",
                target_type="account",
                target_id=str(account_id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "account_ownership_mismatch"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Account not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return account

    @classmethod
    async def get_account_detail(
        cls,
        session: AsyncSession,
        *,
        user: User,
        account_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> AccountDetailResponse:
        account = await cls.get_owned_account_or_404(
            session,
            user=user,
            account_id=account_id,
            request_id=request_id,
            source_ip=source_ip,
        )
        ccy = CurrencyCode(account.currency_code)
        limits = get_currency_limits(ccy)
        daily_used = await cls.compute_daily_outgoing_used(session, account.id)
        daily_remaining = max(Decimal("0"), limits.daily_outgoing_max - daily_used)
        held = await AccountHoldService.compute_held_balance(session, account.id)

        base = AccountResponse.from_orm_account(account, held_balance=held)
        return AccountDetailResponse(
            **base.model_dump(),
            limits=AccountLimitsResponse(
                per_transaction_max=format_monetary_amount(limits.per_transaction_max, ccy),
                daily_outgoing_max=format_monetary_amount(limits.daily_outgoing_max, ccy),
                daily_outgoing_used=format_monetary_amount(daily_used, ccy),
                daily_outgoing_remaining=format_monetary_amount(daily_remaining, ccy),
                simulated_deposit_max=format_monetary_amount(limits.simulated_deposit_max, ccy),
            ),
        )

    @staticmethod
    async def close_account(
        session: AsyncSession,
        *,
        user: User,
        account_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> Account:
        locked = await LedgerPostingService.lock_accounts_in_order(session, [account_id])
        account = locked.get(account_id)
        if account is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Account not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if account.user_id != user.id:
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="AUTHZ_DENIED",
                target_type="account",
                target_id=str(account_id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "close_account_ownership_mismatch"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Account not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if account.status == AccountStatus.CLOSED.value:
            raise AppError(
                code=ErrorCode.ACCOUNT_INVALID_STATE,
                message="Account is already closed.",
                status_code=status.HTTP_409_CONFLICT,
            )

        held = await AccountHoldService.compute_held_balance(session, account.id)
        if account.ledger_balance != Decimal("0") or held > Decimal("0"):
            ccy = CurrencyCode(account.currency_code)
            raise AppError(
                code=ErrorCode.ACCOUNT_NON_ZERO_BALANCE,
                message=(
                    "Account must have zero balance and no active holds before it can be closed."
                ),
                status_code=status.HTTP_409_CONFLICT,
                details={
                    "ledger_balance": format_monetary_amount(account.ledger_balance, ccy),
                    "held_balance": format_monetary_amount(held, ccy),
                    "currency_code": ccy.value,
                },
            )

        account.status = AccountStatus.CLOSED.value
        account.closed_at = datetime.now(UTC)

        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="ACCOUNT_CLOSE",
            target_type="account",
            target_id=str(account.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"account_number": account.account_number},
        )
        await session.commit()
        return account

    @staticmethod
    async def lookup_recipient(
        session: AsyncSession,
        *,
        account_number: str,
    ) -> AccountLookupResponse:
        row = (
            await session.execute(
                select(Account, User.display_name)
                .join(User, Account.user_id == User.id)
                .where(Account.account_number == account_number.strip())
            )
        ).first()
        if row is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Recipient account not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        account: Account = row[0]
        display_name: str = row[1]
        can_receive = account.status in (AccountStatus.ACTIVE.value, AccountStatus.FROZEN.value)
        return AccountLookupResponse(
            account_number=account.account_number,
            currency_code=CurrencyCode(account.currency_code),
            recipient_display_name=mask_recipient_display_name(display_name),
            can_receive=can_receive,
        )
