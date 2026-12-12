"""Service layer for creating, managing, and executing scheduled/recurring transfers."""

from __future__ import annotations

import asyncio
import calendar
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import status
from sqlalchemy import and_, exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.config import get_settings
from joddi.core.enums import AccountStatus, AuditResult, CurrencyCode, TransactionCategory
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import (
    VIENTIANE_TZ,
    format_monetary_amount,
    get_currency_limits,
    parse_monetary_amount,
)
from joddi.modules.accounts.models import Account
from joddi.modules.audit.service import AuditService
from joddi.modules.fx.models import ExchangeRate
from joddi.modules.identity.mfa import MfaService
from joddi.modules.identity.models import User
from joddi.modules.scheduled.models import ScheduledTransfer, ScheduledTransferRun
from joddi.modules.scheduled.schemas import (
    CreateScheduledTransferRequest,
    ProcessDueScheduledResponse,
    ScheduledTransferResponse,
    UpdateScheduledTransferRequest,
)
from joddi.modules.transactions.idempotency import (
    IdempotencyService,
    MoneyMovementResult,
    compute_request_hash,
    run_idempotent_with_retry,
)
from joddi.modules.transactions.schemas import TransferRequest
from joddi.modules.transactions.service import TransactionService

logger = logging.getLogger(__name__)
MAX_CONSECUTIVE_FAILURES = 3
MAX_ACTIVE_SCHEDULES_PER_USER = 50
STALE_PROCESSING_AFTER = timedelta(minutes=5)


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_next_monthly_run(
    anchor: datetime,
    day_of_month: int,
    *,
    after_utc: datetime,
) -> datetime:
    """Return the next monthly occurrence strictly after ``after_utc`` clamped to month length."""
    anchor_local = _normalize_utc(anchor).astimezone(VIENTIANE_TZ)
    year = anchor_local.year
    month = anchor_local.month
    while True:
        month += 1
        if month > 12:
            month = 1
            year += 1
        last_day = calendar.monthrange(year, month)[1]
        clamped_day = min(day_of_month, last_day)
        candidate_local = anchor_local.replace(year=year, month=month, day=clamped_day)
        candidate_utc = candidate_local.astimezone(UTC)
        if candidate_utc > after_utc:
            return candidate_utc


def _initial_monthly_run(day_of_month: int, *, now_utc: datetime) -> datetime:
    now_local = now_utc.astimezone(VIENTIANE_TZ)
    last_day = calendar.monthrange(now_local.year, now_local.month)[1]
    clamped_day = min(day_of_month, last_day)
    candidate_local = now_local.replace(day=clamped_day, hour=9, minute=0, second=0, microsecond=0)
    candidate_utc = candidate_local.astimezone(UTC)
    if candidate_utc > now_utc:
        return candidate_utc
    return compute_next_monthly_run(candidate_local, day_of_month, after_utc=now_utc)


@dataclass(slots=True)
class _ClaimedScheduledItem:
    schedule_id: UUID
    run_id: UUID
    scheduled_for: datetime
    user: User
    source_account_id: UUID
    destination_account_number: str
    amount: Decimal
    currency_code: CurrencyCode
    category: TransactionCategory
    description: str | None


class ScheduledTransferService:
    """Manages customer scheduled transfers and due-run execution."""

    @classmethod
    async def create_scheduled_transfer(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        data: CreateScheduledTransferRequest,
        request_id: UUID,
        source_ip: str | None,
        step_up_token: str | None = None,
        mfa_code: str | None = None,
        idempotency_key: UUID | None = None,
        request_hash: str | None = None,
    ) -> MoneyMovementResult:
        if (
            idempotency_key is not None
            and request_hash is not None
            and await IdempotencyService.has_completed_replay(
                session_factory,
                user_id=user.id,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
        ):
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

        settings = get_settings()
        amount = parse_monetary_amount(data.amount, data.currency_code)
        dest_number = data.destination_account_number.strip()

        if settings.require_email_verification:
            async with session_factory() as check_session:
                fresh_verified_at = (
                    await check_session.execute(
                        select(User.email_verified_at).where(User.id == user.id)
                    )
                ).scalar_one_or_none()
                if fresh_verified_at is None:
                    raise AppError(
                        code=ErrorCode.EMAIL_NOT_VERIFIED,
                        message=(
                            "Please verify your email address before scheduling outgoing transfers."
                        ),
                        status_code=status.HTTP_403_FORBIDDEN,
                    )

        await MfaService.require_step_up_if_needed(
            session_factory,
            user=user,
            action="SCHEDULED_TRANSFER",
            amount=amount,
            currency_code=data.currency_code,
            step_up_token=step_up_token,
            mfa_code=mfa_code,
            request_id=request_id,
            source_ip=source_ip,
        )

        now_utc = datetime.now(UTC)
        if data.schedule_type == "ONE_TIME":
            if data.scheduled_at is None:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    message="scheduled_at is required for ONE_TIME schedules.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            next_run_at = _normalize_utc(data.scheduled_at)
            if next_run_at <= now_utc:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    message="Scheduled execution time must be in the future.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            day_of_month: int | None = None
        else:
            if data.scheduled_at is not None:
                candidate = _normalize_utc(data.scheduled_at)
                if candidate <= now_utc:
                    raise AppError(
                        code=ErrorCode.VALIDATION_ERROR,
                        message="Scheduled execution time must be in the future.",
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    )
                next_run_at = candidate
                day_of_month = data.day_of_month or candidate.astimezone(VIENTIANE_TZ).day
            else:
                if data.day_of_month is None:
                    raise AppError(
                        code=ErrorCode.VALIDATION_ERROR,
                        message="day_of_month or scheduled_at is required for MONTHLY schedules.",
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    )
                day_of_month = data.day_of_month
                next_run_at = _initial_monthly_run(day_of_month, now_utc=now_utc)

        async def _persist_schedule(
            session: AsyncSession, idem_record_id: UUID | None
        ) -> ScheduledTransferResponse:
            await session.execute(select(User.id).where(User.id == user.id).with_for_update())
            active_count = int(
                (
                    await session.execute(
                        select(func.count(ScheduledTransfer.id)).where(
                            ScheduledTransfer.user_id == user.id,
                            ScheduledTransfer.status.in_(("ACTIVE", "PAUSED")),
                        )
                    )
                ).scalar_one()
                or 0
            )
            if active_count >= MAX_ACTIVE_SCHEDULES_PER_USER:
                raise AppError(
                    code=ErrorCode.LIMIT_EXCEEDED,
                    message=(
                        f"Maximum of {MAX_ACTIVE_SCHEDULES_PER_USER} active or paused "
                        "scheduled transfers reached."
                    ),
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

            src = (
                await session.execute(select(Account).where(Account.id == data.source_account_id))
            ).scalar_one_or_none()
            if src is None or src.user_id != user.id:
                if src is not None:
                    await AuditService.log_event(
                        session,
                        actor_id=user.id,
                        actor_role=user.role,
                        action="AUTHZ_DENIED",
                        target_type="account",
                        target_id=str(data.source_account_id),
                        result=AuditResult.DENIED,
                        request_id=request_id,
                        source_ip=source_ip,
                        details={"reason": "scheduled_transfer_source_not_owned"},
                    )
                    await session.commit()
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Source account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

            if src.currency_code != data.currency_code.value:
                raise AppError(
                    code=ErrorCode.CURRENCY_MISMATCH,
                    message="Transfer currency must match source account currency.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            if src.status != AccountStatus.ACTIVE.value:
                raise AppError(
                    code=ErrorCode.ACCOUNT_INVALID_STATE,
                    message="Source account must be ACTIVE to create a scheduled transfer.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            limits = get_currency_limits(data.currency_code)
            if amount > limits.per_transaction_max:
                raise AppError(
                    code=ErrorCode.LIMIT_EXCEEDED,
                    message="Scheduled transfer amount exceeds per-transaction maximum limit.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )

            dest = (
                await session.execute(select(Account).where(Account.account_number == dest_number))
            ).scalar_one_or_none()
            if dest is None:
                raise AppError(
                    code=ErrorCode.RESOURCE_NOT_FOUND,
                    message="Destination account not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if dest.id == src.id:
                raise AppError(
                    code=ErrorCode.SAME_ACCOUNT_TRANSFER,
                    message="Source and destination accounts must be different.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            if dest.status == AccountStatus.CLOSED.value:
                raise AppError(
                    code=ErrorCode.ACCOUNT_INVALID_STATE,
                    message="Cannot schedule transfer to a closed destination account.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            if src.currency_code != dest.currency_code:
                rate_exists = (
                    await session.execute(
                        select(ExchangeRate.id).where(
                            ExchangeRate.base_currency == src.currency_code,
                            ExchangeRate.quote_currency == dest.currency_code,
                            ExchangeRate.is_active.is_(True),
                        )
                    )
                ).scalar_one_or_none()
                if rate_exists is None:
                    raise AppError(
                        code=ErrorCode.FX_RATE_UNAVAILABLE,
                        message="No active exchange rate is available for this currency pair.",
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    )

            row = ScheduledTransfer(
                user_id=user.id,
                source_account_id=src.id,
                destination_account_number=dest_number,
                amount=amount,
                currency_code=data.currency_code.value,
                category=data.category.value,
                schedule_type=data.schedule_type,
                day_of_month=day_of_month,
                next_run_at=next_run_at,
                status="ACTIVE",
                description=data.description,
            )
            session.add(row)
            await session.flush()

            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="SCHEDULED_TRANSFER_CREATE",
                target_type="scheduled_transfer",
                target_id=str(row.id),
                result=AuditResult.SUCCESS,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "schedule_type": row.schedule_type,
                    "currency_code": row.currency_code,
                    "amount": format_monetary_amount(amount, data.currency_code),
                    "next_run_at": row.next_run_at.isoformat(),
                },
            )
            resp = ScheduledTransferResponse.from_orm_schedule(row)
            if idem_record_id is not None:
                await IdempotencyService.mark_completed(
                    session,
                    record_id=idem_record_id,
                    status_code=status.HTTP_201_CREATED,
                    response_body=resp.model_dump(mode="json"),
                    transaction_id=None,
                )
            await session.commit()
            await session.refresh(row)
            return ScheduledTransferResponse.from_orm_schedule(row)

        if idempotency_key is not None and request_hash is not None:
            return await run_idempotent_with_retry(
                session_factory,
                user_id=user.id,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                request_id=request_id,
                posting_fn=_persist_schedule,
            )

        async with session_factory() as session:
            resp = await _persist_schedule(session, None)
            return MoneyMovementResult(
                status_code=status.HTTP_201_CREATED,
                body=resp.model_dump(mode="json"),
                replayed=False,
            )

    @classmethod
    async def list_scheduled_transfers(
        cls,
        session: AsyncSession,
        *,
        user: User,
    ) -> list[tuple[ScheduledTransfer, list[ScheduledTransferRun]]]:
        stmt = (
            select(ScheduledTransfer)
            .where(ScheduledTransfer.user_id == user.id)
            .order_by(ScheduledTransfer.created_at.desc())
        )
        schedules = list((await session.execute(stmt)).scalars().all())
        if not schedules:
            return []

        schedule_ids = [s.id for s in schedules]
        runs = list(
            (
                await session.execute(
                    select(ScheduledTransferRun)
                    .where(ScheduledTransferRun.scheduled_transfer_id.in_(schedule_ids))
                    .order_by(ScheduledTransferRun.executed_at.desc())
                )
            )
            .scalars()
            .all()
        )
        runs_by_schedule: dict[UUID, list[ScheduledTransferRun]] = {sid: [] for sid in schedule_ids}
        for run in runs:
            bucket = runs_by_schedule[run.scheduled_transfer_id]
            if len(bucket) < 5:
                bucket.append(run)
        return [(s, runs_by_schedule[s.id]) for s in schedules]

    @classmethod
    async def update_scheduled_transfer(
        cls,
        session: AsyncSession,
        *,
        user: User,
        schedule_id: UUID,
        data: UpdateScheduledTransferRequest,
        request_id: UUID,
        source_ip: str | None,
    ) -> tuple[ScheduledTransfer, list[ScheduledTransferRun]]:
        row = (
            await session.execute(
                select(ScheduledTransfer)
                .where(ScheduledTransfer.id == schedule_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.user_id != user.id:
            if row is not None:
                await AuditService.log_event(
                    session,
                    actor_id=user.id,
                    actor_role=user.role,
                    action="AUTHZ_DENIED",
                    target_type="scheduled_transfer",
                    target_id=str(schedule_id),
                    result=AuditResult.DENIED,
                    request_id=request_id,
                    source_ip=source_ip,
                    details={"reason": "scheduled_transfer_not_owned"},
                )
                await session.commit()
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Scheduled transfer not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        action = data.action
        now_utc = datetime.now(UTC)
        if action == "PAUSE":
            if row.status != "ACTIVE":
                raise AppError(
                    code=ErrorCode.SCHEDULED_TRANSFER_INVALID_STATE,
                    message="Only ACTIVE scheduled transfers can be paused.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            row.status = "PAUSED"
        elif action == "RESUME":
            if row.status != "PAUSED":
                raise AppError(
                    code=ErrorCode.SCHEDULED_TRANSFER_INVALID_STATE,
                    message="Only PAUSED scheduled transfers can be resumed.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            row.status = "ACTIVE"
            row.failure_count = 0
            row.last_error = None
            if row.schedule_type == "MONTHLY" and row.next_run_at <= now_utc:
                day = row.day_of_month or row.next_run_at.astimezone(VIENTIANE_TZ).day
                row.next_run_at = compute_next_monthly_run(row.next_run_at, day, after_utc=now_utc)
            elif row.schedule_type == "ONE_TIME" and row.next_run_at <= now_utc:
                # Advance to a fresh timestamp so resuming creates a new run slot & idempotency key.
                row.next_run_at = now_utc
        elif action == "CANCEL":
            if row.status not in {"ACTIVE", "PAUSED"}:
                raise AppError(
                    code=ErrorCode.SCHEDULED_TRANSFER_INVALID_STATE,
                    message="Only ACTIVE or PAUSED scheduled transfers can be cancelled.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            row.status = "CANCELLED"

        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action=f"SCHEDULED_TRANSFER_{action}",
            target_type="scheduled_transfer",
            target_id=str(row.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"new_status": row.status},
        )
        await session.commit()
        await session.refresh(row)

        runs = list(
            (
                await session.execute(
                    select(ScheduledTransferRun)
                    .where(ScheduledTransferRun.scheduled_transfer_id == row.id)
                    .order_by(ScheduledTransferRun.executed_at.desc())
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )
        return row, runs

    @classmethod
    async def process_due_transfers(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        now: datetime | None = None,
        limit: int = 50,
        triggered_by_user: User | None = None,
        request_id: UUID | None = None,
        source_ip: str | None = None,
    ) -> ProcessDueScheduledResponse:
        """Claim and execute all due ACTIVE scheduled transfers safely once per slot."""
        run_now = _normalize_utc(now or datetime.now(UTC))
        effective_request_id = request_id or uuid4()

        claimed: list[_ClaimedScheduledItem] = []
        skipped = 0

        async with session_factory() as claim_session:
            stale_cutoff = run_now - STALE_PROCESSING_AFTER
            fresh_processing_exists = exists(
                select(ScheduledTransferRun.id).where(
                    ScheduledTransferRun.scheduled_transfer_id == ScheduledTransfer.id,
                    ScheduledTransferRun.scheduled_for == ScheduledTransfer.next_run_at,
                    ScheduledTransferRun.status == "PROCESSING",
                    ScheduledTransferRun.executed_at > stale_cutoff,
                )
            )
            due_rows = (
                await claim_session.execute(
                    select(ScheduledTransfer, User)
                    .join(User, User.id == ScheduledTransfer.user_id)
                    .where(
                        ScheduledTransfer.status == "ACTIVE",
                        ScheduledTransfer.next_run_at <= run_now,
                        User.status == "ACTIVE",
                        ~fresh_processing_exists,
                    )
                    .order_by(ScheduledTransfer.next_run_at.asc())
                    .limit(limit)
                    .with_for_update(of=ScheduledTransfer, skip_locked=True)
                )
            ).all()
            for schedule, owner in due_rows:
                stale_run = (
                    await claim_session.execute(
                        select(ScheduledTransferRun)
                        .where(
                            and_(
                                ScheduledTransferRun.scheduled_transfer_id == schedule.id,
                                ScheduledTransferRun.scheduled_for == schedule.next_run_at,
                                ScheduledTransferRun.status == "PROCESSING",
                                ScheduledTransferRun.executed_at <= stale_cutoff,
                            )
                        )
                        .with_for_update(skip_locked=True)
                    )
                ).scalar_one_or_none()
                if stale_run is not None:
                    stale_run.executed_at = run_now
                    run = stale_run
                else:
                    run = ScheduledTransferRun(
                        scheduled_transfer_id=schedule.id,
                        scheduled_for=schedule.next_run_at,
                        status="PROCESSING",
                    )
                    try:
                        async with claim_session.begin_nested():
                            claim_session.add(run)
                            await claim_session.flush()
                    except IntegrityError:
                        skipped += 1
                        continue

                claimed.append(
                    _ClaimedScheduledItem(
                        schedule_id=schedule.id,
                        run_id=run.id,
                        scheduled_for=schedule.next_run_at,
                        user=owner,
                        source_account_id=schedule.source_account_id,
                        destination_account_number=schedule.destination_account_number,
                        amount=schedule.amount,
                        currency_code=CurrencyCode(schedule.currency_code),
                        category=TransactionCategory(schedule.category),
                        description=schedule.description,
                    )
                )
            await claim_session.commit()

        succeeded = 0
        failed = 0

        for item in claimed:
            amount_str = format_monetary_amount(item.amount, item.currency_code)
            transfer_req = TransferRequest(
                source_account_id=item.source_account_id,
                destination_account_number=item.destination_account_number,
                amount=amount_str,
                currency_code=item.currency_code,
                category=item.category,
                memo=item.description or f"Scheduled transfer ({item.scheduled_for.date()})",
            )
            idem_key = uuid5(
                NAMESPACE_URL,
                f"joddi-scheduled:{item.schedule_id}:{item.scheduled_for.isoformat()}",
            )
            req_hash = compute_request_hash(
                "POST",
                "/api/v1/transactions/transfers",
                transfer_req.model_dump(mode="json"),
            )

            txn_id: UUID | None = None
            err_code: str | None = None
            err_msg: str | None = None

            try:
                result = await TransactionService.execute_transfer(
                    session_factory,
                    user=item.user,
                    data=transfer_req,
                    idempotency_key=idem_key,
                    request_hash=req_hash,
                    request_id=effective_request_id,
                    source_ip=source_ip,
                    enforce_step_up=False,
                )
                if result.status_code >= 400 or "id" not in result.body:
                    err_obj = result.body.get("error") if isinstance(result.body, dict) else None
                    err_code = (
                        str(err_obj.get("code"))
                        if isinstance(err_obj, dict) and err_obj.get("code")
                        else ErrorCode.INTERNAL_SERVER_ERROR.value
                    )
                    err_msg = (
                        str(err_obj.get("message"))[:255]
                        if isinstance(err_obj, dict) and err_obj.get("message")
                        else "Scheduled transfer execution failed."
                    )
                    failed += 1
                else:
                    txn_id = UUID(str(result.body["id"]))
                    succeeded += 1
            except AppError as exc:
                err_code = exc.code.value
                err_msg = exc.message[:255]
                failed += 1
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "Unexpected error executing scheduled transfer %s", item.schedule_id
                )
                err_code = ErrorCode.INTERNAL_SERVER_ERROR.value
                err_msg = str(exc)[:255] or "Unexpected execution error."
                failed += 1

            async with session_factory() as finalize_session:
                schedule_row = (
                    await finalize_session.execute(
                        select(ScheduledTransfer)
                        .where(ScheduledTransfer.id == item.schedule_id)
                        .with_for_update()
                    )
                ).scalar_one()
                run_row = (
                    await finalize_session.execute(
                        select(ScheduledTransferRun)
                        .where(ScheduledTransferRun.id == item.run_id)
                        .with_for_update()
                    )
                ).scalar_one()

                finished_at = datetime.now(UTC)
                run_row.executed_at = finished_at
                schedule_row.last_run_at = finished_at

                if txn_id is not None:
                    run_row.status = "SUCCEEDED"
                    run_row.transaction_id = txn_id
                    schedule_row.failure_count = 0
                    schedule_row.last_error = None
                    if schedule_row.status != "CANCELLED":
                        if schedule_row.schedule_type == "ONE_TIME":
                            schedule_row.status = "COMPLETED"
                        elif schedule_row.status == "ACTIVE":
                            day = (
                                schedule_row.day_of_month
                                or item.scheduled_for.astimezone(VIENTIANE_TZ).day
                            )
                            schedule_row.next_run_at = compute_next_monthly_run(
                                item.scheduled_for,
                                day,
                                after_utc=max(run_now, item.scheduled_for),
                            )
                else:
                    run_row.status = "FAILED"
                    run_row.error_code = err_code
                    run_row.error_message = err_msg
                    schedule_row.failure_count += 1
                    schedule_row.last_error = err_msg
                    if schedule_row.status != "CANCELLED":
                        if (
                            schedule_row.schedule_type == "ONE_TIME"
                            or schedule_row.failure_count >= MAX_CONSECUTIVE_FAILURES
                        ):
                            schedule_row.status = "PAUSED"
                        elif schedule_row.status == "ACTIVE":
                            day = (
                                schedule_row.day_of_month
                                or item.scheduled_for.astimezone(VIENTIANE_TZ).day
                            )
                            schedule_row.next_run_at = compute_next_monthly_run(
                                item.scheduled_for,
                                day,
                                after_utc=max(run_now, item.scheduled_for),
                            )

                await AuditService.log_event(
                    finalize_session,
                    actor_id=triggered_by_user.id if triggered_by_user else item.user.id,
                    actor_role=triggered_by_user.role if triggered_by_user else item.user.role,
                    action="SCHEDULED_TRANSFER_EXECUTE",
                    target_type="scheduled_transfer",
                    target_id=str(schedule_row.id),
                    result=AuditResult.SUCCESS if txn_id is not None else AuditResult.FAILURE,
                    request_id=effective_request_id,
                    source_ip=source_ip,
                    details={
                        "scheduled_for": item.scheduled_for.isoformat(),
                        "transaction_id": str(txn_id) if txn_id else None,
                        "error_code": err_code,
                        "next_status": schedule_row.status,
                    },
                )
                await finalize_session.commit()

        return ProcessDueScheduledResponse(
            processed=len(claimed),
            succeeded=succeeded,
            failed=failed,
            skipped=skipped,
        )


async def run_scheduled_transfer_worker(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    poll_seconds: float,
) -> None:
    """Periodic background loop processing due scheduled transfers until cancelled."""
    while True:
        try:
            await ScheduledTransferService.process_due_transfers(session_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduled transfer worker tick failed.")
        await asyncio.sleep(poll_seconds)
