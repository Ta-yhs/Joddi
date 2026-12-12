"""Service layer for account holds, fee charging, and interest calculation/posting."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from uuid import UUID

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.enums import (
    CURRENCY_MINOR_UNITS,
    AccountStatus,
    AuditResult,
    CurrencyCode,
    LedgerSide,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
)
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import format_monetary_amount, parse_monetary_amount
from joddi.core.security import mask_account_number
from joddi.modules.accounts.models import Account
from joddi.modules.audit.service import AuditService
from joddi.modules.holds_fees.models import AccountHold, InterestAccrual
from joddi.modules.holds_fees.schemas import (
    AccountHoldResponse,
    ChargeFeeRequest,
    InterestAccrualResponse,
    InterestRunRequest,
    InterestRunResponse,
    PlaceHoldRequest,
)
from joddi.modules.identity.models import User
from joddi.modules.ledger.service import LedgerPostingService, PostingLine
from joddi.modules.transactions.idempotency import IdempotencyService
from joddi.modules.transactions.models import Transaction
from joddi.modules.transactions.schemas import TransactionResponse


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class AccountHoldService:
    """Computes held/available balances and manages holds, fee charges, and interest runs."""

    @staticmethod
    async def compute_held_balance(
        session: AsyncSession,
        account_id: UUID,
        *,
        now: datetime | None = None,
    ) -> Decimal:
        run_now = _normalize_utc(now or datetime.now(UTC))
        total = (
            await session.execute(
                select(func.coalesce(func.sum(AccountHold.amount), Decimal("0"))).where(
                    AccountHold.account_id == account_id,
                    AccountHold.status == "ACTIVE",
                    or_(AccountHold.expires_at.is_(None), AccountHold.expires_at > run_now),
                )
            )
        ).scalar_one()
        return total or Decimal("0")

    @staticmethod
    async def compute_held_balances(
        session: AsyncSession,
        account_ids: Sequence[UUID],
        *,
        now: datetime | None = None,
    ) -> dict[UUID, Decimal]:
        if not account_ids:
            return {}
        run_now = _normalize_utc(now or datetime.now(UTC))
        rows = (
            await session.execute(
                select(
                    AccountHold.account_id,
                    func.coalesce(func.sum(AccountHold.amount), Decimal("0")),
                )
                .where(
                    AccountHold.account_id.in_(list(account_ids)),
                    AccountHold.status == "ACTIVE",
                    or_(AccountHold.expires_at.is_(None), AccountHold.expires_at > run_now),
                )
                .group_by(AccountHold.account_id)
            )
        ).all()
        return {row[0]: (row[1] or Decimal("0")) for row in rows}

    @classmethod
    async def list_holds_for_account(
        cls,
        session: AsyncSession,
        *,
        account_id: UUID,
    ) -> tuple[list[AccountHold], Decimal]:
        holds = list(
            (
                await session.execute(
                    select(AccountHold)
                    .where(AccountHold.account_id == account_id)
                    .order_by(AccountHold.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        held = await cls.compute_held_balance(session, account_id)
        return holds, held

    @classmethod
    async def place_hold(
        cls,
        session: AsyncSession,
        *,
        admin: User,
        account_id: UUID,
        data: PlaceHoldRequest,
        request_id: UUID,
        source_ip: str | None,
        idempotency_record_id: UUID | None = None,
    ) -> AccountHold:
        locked = await LedgerPostingService.lock_accounts_in_order(session, [account_id])
        account = locked.get(account_id)
        if account is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Account not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if account.status != AccountStatus.ACTIVE.value:
            raise AppError(
                code=ErrorCode.ACCOUNT_INVALID_STATE,
                message="Holds can only be placed on ACTIVE accounts.",
                status_code=status.HTTP_409_CONFLICT,
            )

        ccy = CurrencyCode(account.currency_code)
        try:
            hold_amount = parse_monetary_amount(data.amount, ccy)
        except ValueError as exc:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                message=str(exc),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            ) from exc

        now_utc = datetime.now(UTC)
        expires_at: datetime | None = None
        if data.expires_at is not None:
            expires_at = _normalize_utc(data.expires_at)
            if expires_at <= now_utc:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    message="Hold expiration timestamp must be in the future.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

        held = await cls.compute_held_balance(session, account.id, now=now_utc)
        available = account.ledger_balance - held
        if available < hold_amount:
            raise AppError(
                code=ErrorCode.INSUFFICIENT_FUNDS,
                message="Insufficient available balance for this hold.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                details={
                    "account_id": str(account.id),
                    "available_balance": format_monetary_amount(available, ccy),
                    "requested_amount": format_monetary_amount(hold_amount, ccy),
                    "currency_code": ccy.value,
                },
            )

        hold = AccountHold(
            account_id=account.id,
            created_by_user_id=admin.id,
            amount=hold_amount,
            currency_code=ccy.value,
            reason=data.reason.strip(),
            status="ACTIVE",
            expires_at=expires_at,
        )
        session.add(hold)
        await session.flush()

        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="ACCOUNT_HOLD_PLACE",
            target_type="account_hold",
            target_id=str(hold.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "account_id": str(account.id),
                "amount": format_monetary_amount(hold_amount, ccy),
                "currency_code": ccy.value,
                "reason": hold.reason,
            },
        )
        if idempotency_record_id is not None:
            await session.refresh(hold)
            await IdempotencyService.mark_completed(
                session,
                record_id=idempotency_record_id,
                status_code=status.HTTP_201_CREATED,
                response_body=AccountHoldResponse.from_orm_hold(hold).model_dump(mode="json"),
            )
        await session.commit()
        await session.refresh(hold)
        return hold

    @classmethod
    async def release_hold(
        cls,
        session: AsyncSession,
        *,
        admin: User,
        hold_id: UUID,
        reason: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> AccountHold:
        hold = (
            await session.execute(
                select(AccountHold).where(AccountHold.id == hold_id).with_for_update()
            )
        ).scalar_one_or_none()
        if hold is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Hold not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        await LedgerPostingService.lock_accounts_in_order(session, [hold.account_id])
        now_utc = datetime.now(UTC)

        if hold.status != "ACTIVE":
            raise AppError(
                code=ErrorCode.HOLD_INVALID_STATE,
                message=f"Hold cannot be released from status {hold.status}.",
                status_code=status.HTTP_409_CONFLICT,
            )
        if hold.expires_at is not None and hold.expires_at <= now_utc:
            hold.status = "EXPIRED"
            hold.released_at = now_utc
            await session.commit()
            raise AppError(
                code=ErrorCode.HOLD_INVALID_STATE,
                message="Hold has already expired.",
                status_code=status.HTTP_409_CONFLICT,
            )

        hold.status = "RELEASED"
        hold.released_at = now_utc

        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="ACCOUNT_HOLD_RELEASE",
            target_type="account_hold",
            target_id=str(hold.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"account_id": str(hold.account_id), "reason": reason.strip()},
        )
        await session.commit()
        await session.refresh(hold)
        return hold

    @classmethod
    async def capture_hold(
        cls,
        session: AsyncSession,
        *,
        admin: User,
        hold_id: UUID,
        reason: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> AccountHold:
        hold = (
            await session.execute(
                select(AccountHold).where(AccountHold.id == hold_id).with_for_update()
            )
        ).scalar_one_or_none()
        if hold is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Hold not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        locked = await LedgerPostingService.lock_accounts_in_order(session, [hold.account_id])
        account = locked[hold.account_id]
        now_utc = datetime.now(UTC)

        if hold.status != "ACTIVE":
            raise AppError(
                code=ErrorCode.HOLD_INVALID_STATE,
                message=f"Hold cannot be captured from status {hold.status}.",
                status_code=status.HTTP_409_CONFLICT,
            )
        if hold.expires_at is not None and hold.expires_at <= now_utc:
            hold.status = "EXPIRED"
            hold.released_at = now_utc
            await session.commit()
            raise AppError(
                code=ErrorCode.HOLD_INVALID_STATE,
                message="Hold has already expired and cannot be captured.",
                status_code=status.HTTP_409_CONFLICT,
            )

        hold.status = "CAPTURED"
        hold.released_at = now_utc
        await session.flush()

        other_held = await cls.compute_held_balance(session, account.id, now=now_utc)
        if account.ledger_balance - other_held < hold.amount:
            raise AppError(
                code=ErrorCode.INSUFFICIENT_FUNDS,
                message="Insufficient available balance to capture this hold.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )

        ccy = CurrencyCode(account.currency_code)
        gl_1000 = await LedgerPostingService.get_gl_account(session, f"1000-{ccy.value}")
        txn = Transaction(
            type=TransactionType.WITHDRAWAL.value,
            status=TransactionStatus.COMPLETED.value,
            source_account_id=account.id,
            destination_account_id=None,
            amount=hold.amount,
            currency_code=ccy.value,
            category=TransactionCategory.OTHER.value,
            initiated_by_user_id=admin.id,
            memo=f"Hold capture: {reason.strip()} ({hold.reason})"[:255],
            completed_at=now_utc,
        )
        session.add(txn)
        await session.flush()

        await LedgerPostingService.post_journal(
            session,
            transaction_id=txn.id,
            description=f"Hold capture {hold.id} on {mask_account_number(account.account_number)}"[
                :255
            ],
            lines=[
                PostingLine(
                    side=LedgerSide.DEBIT,
                    amount=hold.amount,
                    currency_code=ccy,
                    account_id=account.id,
                ),
                PostingLine(
                    side=LedgerSide.CREDIT,
                    amount=hold.amount,
                    currency_code=ccy,
                    gl_account_id=gl_1000.id,
                ),
            ],
            locked_accounts=locked,
        )
        hold.captured_transaction_id = txn.id

        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="ACCOUNT_HOLD_CAPTURE",
            target_type="account_hold",
            target_id=str(hold.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "account_id": str(account.id),
                "transaction_id": str(txn.id),
                "amount": format_monetary_amount(hold.amount, ccy),
                "currency_code": ccy.value,
                "reason": reason.strip(),
            },
        )
        await session.commit()
        await session.refresh(hold)
        return hold

    @classmethod
    async def charge_fee(
        cls,
        session: AsyncSession,
        *,
        admin: User,
        account_id: UUID,
        data: ChargeFeeRequest,
        request_id: UUID,
        source_ip: str | None,
        idempotency_record_id: UUID | None = None,
    ) -> Transaction:
        locked = await LedgerPostingService.lock_accounts_in_order(session, [account_id])
        account = locked.get(account_id)
        if account is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Account not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if account.status == AccountStatus.CLOSED.value:
            raise AppError(
                code=ErrorCode.ACCOUNT_INVALID_STATE,
                message="Cannot charge fees on a CLOSED account.",
                status_code=status.HTTP_409_CONFLICT,
            )

        ccy = CurrencyCode(account.currency_code)
        try:
            fee_amount = parse_monetary_amount(data.amount, ccy)
        except ValueError as exc:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                message=str(exc),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            ) from exc

        now_utc = datetime.now(UTC)
        held = await cls.compute_held_balance(session, account.id, now=now_utc)
        available = account.ledger_balance - held
        if available < fee_amount:
            raise AppError(
                code=ErrorCode.INSUFFICIENT_FUNDS,
                message="Insufficient available balance to pay fee.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                details={
                    "account_id": str(account.id),
                    "available_balance": format_monetary_amount(available, ccy),
                    "requested_amount": format_monetary_amount(fee_amount, ccy),
                    "currency_code": ccy.value,
                },
            )

        gl_4000 = await LedgerPostingService.get_gl_account(session, f"4000-{ccy.value}")
        txn = Transaction(
            type=TransactionType.FEE.value,
            status=TransactionStatus.COMPLETED.value,
            source_account_id=account.id,
            destination_account_id=None,
            amount=fee_amount,
            currency_code=ccy.value,
            category=TransactionCategory.OTHER.value,
            initiated_by_user_id=admin.id,
            memo=data.description.strip(),
            completed_at=now_utc,
        )
        session.add(txn)
        await session.flush()

        await LedgerPostingService.post_journal(
            session,
            transaction_id=txn.id,
            description=(
                f"Fee charge on {mask_account_number(account.account_number)}: "
                f"{data.description.strip()}"
            )[:255],
            lines=[
                PostingLine(
                    side=LedgerSide.DEBIT,
                    amount=fee_amount,
                    currency_code=ccy,
                    account_id=account.id,
                ),
                PostingLine(
                    side=LedgerSide.CREDIT,
                    amount=fee_amount,
                    currency_code=ccy,
                    gl_account_id=gl_4000.id,
                ),
            ],
            locked_accounts=locked,
        )

        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="ACCOUNT_FEE_CHARGE",
            target_type="transaction",
            target_id=str(txn.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "account_id": str(account.id),
                "amount": format_monetary_amount(fee_amount, ccy),
                "currency_code": ccy.value,
                "description": data.description.strip(),
            },
        )
        if idempotency_record_id is not None:
            await session.refresh(txn)
            await IdempotencyService.mark_completed(
                session,
                record_id=idempotency_record_id,
                status_code=status.HTTP_201_CREATED,
                response_body=TransactionResponse.from_orm_transaction(txn).model_dump(mode="json"),
                transaction_id=txn.id,
            )
        await session.commit()
        await session.refresh(txn)
        return txn

    @classmethod
    async def run_interest(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        admin: User,
        data: InterestRunRequest,
        request_id: UUID,
        source_ip: str | None,
    ) -> InterestRunResponse:
        days = (data.period_end - data.period_start).days + 1
        async with session_factory() as init_session:
            candidate_ids = list(
                (
                    await init_session.execute(
                        select(Account.id)
                        .where(
                            Account.status == AccountStatus.ACTIVE.value,
                            Account.ledger_balance > Decimal("0"),
                            Account.annual_interest_rate_bps > 0,
                        )
                        .order_by(Account.id.asc())
                    )
                )
                .scalars()
                .all()
            )
            gl_5000_by_ccy = {
                ccy: await LedgerPostingService.get_gl_account(init_session, f"5000-{ccy.value}")
                for ccy in CurrencyCode
            }

        accruals: list[InterestAccrual] = []
        totals_raw: dict[CurrencyCode, Decimal] = defaultdict(lambda: Decimal("0"))
        now_utc = datetime.now(UTC)

        for account_id in candidate_ids:
            async with session_factory() as acc_session:
                locked = await LedgerPostingService.lock_accounts_in_order(
                    acc_session, [account_id]
                )
                account = locked.get(account_id)
                if (
                    account is None
                    or account.status != AccountStatus.ACTIVE.value
                    or account.ledger_balance <= 0
                    or account.annual_interest_rate_bps <= 0
                ):
                    continue

                overlapping = (
                    await acc_session.execute(
                        select(InterestAccrual.id).where(
                            InterestAccrual.account_id == account.id,
                            InterestAccrual.period_start <= data.period_end,
                            InterestAccrual.period_end >= data.period_start,
                        )
                    )
                ).first()
                if overlapping is not None:
                    continue

                ccy = CurrencyCode(account.currency_code)
                minor_units = CURRENCY_MINOR_UNITS[ccy]
                quantizer = Decimal("1") if minor_units == 0 else Decimal(f"1e-{minor_units}")
                raw_interest = (
                    account.ledger_balance
                    * (Decimal(account.annual_interest_rate_bps) / Decimal("10000"))
                    * Decimal(days)
                    / Decimal("365")
                )
                interest_amount = raw_interest.quantize(quantizer, rounding=ROUND_HALF_EVEN)

                accrual = InterestAccrual(
                    account_id=account.id,
                    period_start=data.period_start,
                    period_end=data.period_end,
                    principal_balance=account.ledger_balance,
                    annual_rate_bps=account.annual_interest_rate_bps,
                    interest_amount=interest_amount,
                    currency_code=ccy.value,
                )
                try:
                    acc_session.add(accrual)
                    await acc_session.flush()
                except IntegrityError:
                    await acc_session.rollback()
                    continue

                if interest_amount > Decimal("0"):
                    gl_5000 = gl_5000_by_ccy[ccy]
                    txn = Transaction(
                        type=TransactionType.INTEREST.value,
                        status=TransactionStatus.COMPLETED.value,
                        source_account_id=None,
                        destination_account_id=account.id,
                        amount=interest_amount,
                        currency_code=ccy.value,
                        category=TransactionCategory.OTHER.value,
                        initiated_by_user_id=admin.id,
                        memo=f"Interest accrual ({data.period_start} to {data.period_end})",
                        completed_at=now_utc,
                    )
                    acc_session.add(txn)
                    await acc_session.flush()

                    await LedgerPostingService.post_journal(
                        acc_session,
                        transaction_id=txn.id,
                        description=(
                            f"Interest credit on {mask_account_number(account.account_number)} "
                            f"({data.period_start}..{data.period_end})"
                        )[:255],
                        lines=[
                            PostingLine(
                                side=LedgerSide.DEBIT,
                                amount=interest_amount,
                                currency_code=ccy,
                                gl_account_id=gl_5000.id,
                            ),
                            PostingLine(
                                side=LedgerSide.CREDIT,
                                amount=interest_amount,
                                currency_code=ccy,
                                account_id=account.id,
                            ),
                        ],
                        locked_accounts=locked,
                    )
                    accrual.transaction_id = txn.id
                    totals_raw[ccy] += interest_amount

                await acc_session.commit()
                accruals.append(accrual)

        totals_formatted = {
            ccy.value: format_monetary_amount(total, ccy) for ccy, total in totals_raw.items()
        }
        async with session_factory() as audit_session:
            await AuditService.log_event(
                audit_session,
                actor_id=admin.id,
                actor_role=admin.role,
                action="INTEREST_RUN",
                target_type="interest_run",
                target_id=f"{data.period_start}:{data.period_end}",
                result=AuditResult.SUCCESS,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "processed_accounts": len(accruals),
                    "totals": totals_formatted,
                },
            )
            await audit_session.commit()

        return InterestRunResponse(
            period_start=data.period_start,
            period_end=data.period_end,
            processed_accounts=len(accruals),
            total_credited_by_currency=totals_formatted,
            accruals=[InterestAccrualResponse.from_orm_accrual(row) for row in accruals],
        )
