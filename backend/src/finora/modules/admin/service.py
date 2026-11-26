"""Mini Admin & Integrity services: compensating reversals, freezes, reconciliations, audit logs."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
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
    ReconciliationRunType,
    ReconciliationStatus,
    TransactionStatus,
    TransactionType,
)
from finora.core.errors import AppError, ErrorBody, ErrorCode, ErrorEnvelope
from finora.core.money import format_monetary_amount, vientiane_date_range_to_utc
from finora.core.pagination import PaginationMeta, decode_cursor, encode_cursor
from finora.modules.accounts.models import Account
from finora.modules.admin.models import ReconciliationRun
from finora.modules.admin.schemas import (
    AuditLogEntry,
    PaginatedAuditLogs,
    PaginatedReconciliations,
    ReconciliationRunResponse,
    ReversalResponse,
)
from finora.modules.audit.models import AuditLog
from finora.modules.audit.service import AuditService
from finora.modules.identity.models import User
from finora.modules.ledger.models import JournalEntry, LedgerEntry
from finora.modules.ledger.service import LedgerPostingService, PostingLine
from finora.modules.transactions.idempotency import IdempotencyService
from finora.modules.transactions.models import Transaction
from finora.modules.transactions.schemas import PaginatedTransactions, TransactionResponse
from finora.modules.transactions.service import (
    MAX_RETRY_ATTEMPTS,
    RETRY_BACKOFF_SECONDS,
    RETRYABLE_SQLSTATES,
    MoneyMovementResult,
)


def _is_retryable_db_error(exc: DBAPIError) -> bool:
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate in RETRYABLE_SQLSTATES


def _error_snapshot(exc: AppError, request_id: UUID) -> dict[str, Any]:
    envelope = ErrorEnvelope(
        error=ErrorBody(code=exc.code.value, message=exc.message, details=exc.details),
        request_id=str(request_id),
        timestamp=datetime.now(UTC),
    )
    return envelope.model_dump(mode="json")


class AdminService:
    """Privileged integrity tooling for ADMIN role (FR-ADM-001, FR-LED-003, FIT-6, FIT-8)."""

    @staticmethod
    async def list_transactions(
        session: AsyncSession,
        *,
        transaction_id: UUID | None = None,
        account_id: UUID | None = None,
        user_id: UUID | None = None,
        txn_type: TransactionType | None = None,
        txn_status: TransactionStatus | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> PaginatedTransactions:
        conditions: list[Any] = []

        if transaction_id is not None:
            conditions.append(Transaction.id == transaction_id)
        if account_id is not None:
            conditions.append(
                or_(
                    Transaction.source_account_id == account_id,
                    Transaction.destination_account_id == account_id,
                )
            )
        if user_id is not None:
            user_acc_ids = list(
                (await session.execute(select(Account.id).where(Account.user_id == user_id)))
                .scalars()
                .all()
            )
            if user_acc_ids:
                conditions.append(
                    or_(
                        Transaction.initiated_by_user_id == user_id,
                        Transaction.source_account_id.in_(user_acc_ids),
                        Transaction.destination_account_id.in_(user_acc_ids),
                    )
                )
            else:
                conditions.append(Transaction.initiated_by_user_id == user_id)

        if txn_type is not None:
            conditions.append(Transaction.type == txn_type.value)
        if txn_status is not None:
            conditions.append(Transaction.status == txn_status.value)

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

        stmt = select(Transaction)
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(Transaction.created_at.desc(), Transaction.id.desc()).limit(limit + 1)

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
            pagination=PaginationMeta(limit=limit, next_cursor=next_cursor, has_more=has_more),
        )

    @classmethod
    async def reverse_transaction(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        admin: User,
        transaction_id: UUID,
        reason: str,
        idempotency_key: UUID,
        request_hash: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> MoneyMovementResult:
        """Post a compensating REVERSAL transaction & journal leaving originals untouched."""
        claim = await IdempotencyService.claim_or_replay(
            session_factory,
            user_id=admin.id,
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
                    resp = await cls._post_reversal_tx(
                        session,
                        admin=admin,
                        transaction_id=transaction_id,
                        reason=reason,
                        idem_record_id=claim.record_id,
                        request_id=request_id,
                        source_ip=source_ip,
                    )
                    return MoneyMovementResult(
                        status_code=status.HTTP_201_CREATED,
                        body=resp.model_dump(mode="json"),
                        replayed=False,
                    )
            except DBAPIError as exc:
                if _is_retryable_db_error(exc) and attempt < MAX_RETRY_ATTEMPTS - 1:
                    last_db_error = exc
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS[attempt])
                    continue
                err_body = _error_snapshot(
                    AppError(
                        code=ErrorCode.INTERNAL_SERVER_ERROR,
                        message="Reversal failed due to a database error.",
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
                await IdempotencyService.mark_failed(
                    session_factory,
                    record_id=claim.record_id,
                    status_code=exc.status_code,
                    response_body=_error_snapshot(exc, request_id),
                )
                raise
            except Exception:
                err_body = _error_snapshot(
                    AppError(
                        code=ErrorCode.INTERNAL_SERVER_ERROR,
                        message="An unexpected error occurred during reversal.",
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

    @staticmethod
    async def _post_reversal_tx(
        session: AsyncSession,
        *,
        admin: User,
        transaction_id: UUID,
        reason: str,
        idem_record_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> ReversalResponse:
        # 1. Serialize concurrent reversals on the same transaction row
        orig = (
            await session.execute(
                select(Transaction).where(Transaction.id == transaction_id).with_for_update()
            )
        ).scalar_one_or_none()
        if orig is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Transaction not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if orig.status == TransactionStatus.REVERSED.value:
            raise AppError(
                code=ErrorCode.TRANSACTION_ALREADY_REVERSED,
                message="Transaction has already been reversed.",
                status_code=status.HTTP_409_CONFLICT,
            )

        if orig.type == TransactionType.REVERSAL.value:
            raise AppError(
                code=ErrorCode.REVERSAL_NOT_ALLOWED,
                message="A REVERSAL transaction cannot itself be reversed.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )

        if orig.status != TransactionStatus.COMPLETED.value:
            raise AppError(
                code=ErrorCode.REVERSAL_NOT_ALLOWED,
                message="Only COMPLETED transactions can be reversed.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                details={"current_status": orig.status},
            )

        # 2. Load original immutable journal & ledger lines
        orig_journal = (
            await session.execute(
                select(JournalEntry).where(JournalEntry.transaction_id == orig.id)
            )
        ).scalar_one_or_none()
        if orig_journal is None:
            raise AppError(
                code=ErrorCode.INTERNAL_SERVER_ERROR,
                message="Completed transaction is missing its posted journal entry.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        orig_lines = list(
            (
                await session.execute(
                    select(LedgerEntry).where(LedgerEntry.journal_entry_id == orig_journal.id)
                )
            )
            .scalars()
            .all()
        )

        # 3. Lock all affected customer accounts in ascending account.id order (CON-2)
        involved_account_ids = [
            line.account_id for line in orig_lines if line.account_id is not None
        ]
        locked_accounts = await LedgerPostingService.lock_accounts_in_order(
            session, involved_account_ids
        )

        # 4. Build mirrored compensating lines and validate account states & sufficient funds
        mirrored_lines: list[PostingLine] = []
        for line in orig_lines:
            flipped_side = (
                LedgerSide.CREDIT if line.side == LedgerSide.DEBIT.value else LedgerSide.DEBIT
            )
            ccy = CurrencyCode(line.currency_code)

            if line.account_id is not None:
                acc = locked_accounts.get(line.account_id)
                if acc is None:
                    raise AppError(
                        code=ErrorCode.INTERNAL_SERVER_ERROR,
                        message="Affected customer account could not be locked.",
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                if acc.status == AccountStatus.CLOSED.value:
                    raise AppError(
                        code=ErrorCode.ACCOUNT_INVALID_STATE,
                        message="Cannot reverse a transaction involving a closed account.",
                        status_code=status.HTTP_409_CONFLICT,
                        details={"account_id": str(acc.id)},
                    )
                if flipped_side == LedgerSide.DEBIT and acc.ledger_balance < line.amount:
                    raise AppError(
                        code=ErrorCode.INSUFFICIENT_FUNDS,
                        message=(
                            "Reversal rejected: account lacks sufficient funds to debit back."
                        ),
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        details={
                            "account_id": str(acc.id),
                            "available_balance": format_monetary_amount(acc.ledger_balance, ccy),
                            "requested_amount": format_monetary_amount(line.amount, ccy),
                            "currency_code": ccy.value,
                        },
                    )

            mirrored_lines.append(
                PostingLine(
                    side=flipped_side,
                    amount=line.amount,
                    currency_code=ccy,
                    account_id=line.account_id,
                    gl_account_id=line.gl_account_id,
                )
            )

        # 5. Create REVERSAL transaction & post compensating journal atomically
        now = datetime.now(UTC)
        reversal_txn = Transaction(
            type=TransactionType.REVERSAL.value,
            status=TransactionStatus.COMPLETED.value,
            source_account_id=orig.destination_account_id,
            destination_account_id=orig.source_account_id,
            amount=orig.amount,
            currency_code=orig.currency_code,
            category=orig.category,
            reversed_transaction_id=orig.id,
            initiated_by_user_id=admin.id,
            memo=f"Reversal of {orig.id}",
            reversal_reason=reason,
            completed_at=now,
        )
        session.add(reversal_txn)
        orig.status = TransactionStatus.REVERSED.value
        orig.reversal_reason = reason
        await session.flush()

        await LedgerPostingService.post_journal(
            session,
            transaction_id=reversal_txn.id,
            reversed_journal_id=orig_journal.id,
            description=f"Compensating reversal of txn {orig.id}: {reason[:120]}",
            lines=mirrored_lines,
            locked_accounts=locked_accounts,
        )

        response = ReversalResponse(
            reversal_transaction=TransactionResponse.from_orm_transaction(reversal_txn),
            original_transaction_status=TransactionStatus.REVERSED,
        )
        await IdempotencyService.mark_completed(
            session,
            record_id=idem_record_id,
            status_code=status.HTTP_201_CREATED,
            response_body=response.model_dump(mode="json"),
            transaction_id=reversal_txn.id,
        )
        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="REVERSE_TXN",
            target_type="transaction",
            target_id=str(orig.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "original_transaction_id": str(orig.id),
                "reversal_transaction_id": str(reversal_txn.id),
                "amount": response.reversal_transaction.amount,
                "currency_code": orig.currency_code,
                "reason": reason,
            },
        )
        await session.commit()
        return response

    @staticmethod
    async def freeze_account(
        session: AsyncSession,
        *,
        admin: User,
        account_id: UUID,
        reason: str,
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
        if account.status != AccountStatus.ACTIVE.value:
            raise AppError(
                code=ErrorCode.ACCOUNT_INVALID_STATE,
                message=f"Only ACTIVE accounts can be frozen (current status: {account.status}).",
                status_code=status.HTTP_409_CONFLICT,
            )

        account.status = AccountStatus.FROZEN.value
        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="FREEZE_ACCOUNT",
            target_type="account",
            target_id=str(account.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"account_number": account.account_number, "reason": reason},
        )
        await session.commit()
        return account

    @staticmethod
    async def unfreeze_account(
        session: AsyncSession,
        *,
        admin: User,
        account_id: UUID,
        reason: str,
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
        if account.status != AccountStatus.FROZEN.value:
            raise AppError(
                code=ErrorCode.ACCOUNT_INVALID_STATE,
                message=f"Only FROZEN accounts can be unfrozen (current status: {account.status}).",
                status_code=status.HTTP_409_CONFLICT,
            )

        account.status = AccountStatus.ACTIVE.value
        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="UNFREEZE_ACCOUNT",
            target_type="account",
            target_id=str(account.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"account_number": account.account_number, "reason": reason},
        )
        await session.commit()
        return account

    @staticmethod
    async def trigger_reconciliation(
        session: AsyncSession,
        *,
        triggered_by_user: User | None,
        run_type: ReconciliationRunType,
        request_id: UUID,
        source_ip: str | None,
    ) -> ReconciliationRun:
        started_at = datetime.now(UTC)
        report = await LedgerPostingService.verify_ledger_invariants(session)
        completed_at = datetime.now(UTC)

        run_status = (
            ReconciliationStatus.PASSED if report.passed else ReconciliationStatus.DISCREPANCY
        )
        run = ReconciliationRun(
            triggered_by_user_id=triggered_by_user.id if triggered_by_user else None,
            run_type=run_type.value,
            status=run_status.value,
            checks_summary=report.checks_summary,
            discrepancies=report.discrepancies if report.discrepancies else None,
            started_at=started_at,
            completed_at=completed_at,
        )
        session.add(run)
        await session.flush()

        await AuditService.log_event(
            session,
            actor_id=triggered_by_user.id if triggered_by_user else None,
            actor_role=triggered_by_user.role if triggered_by_user else "SYSTEM",
            action="RECONCILIATION_RUN",
            target_type="reconciliation_run",
            target_id=str(run.id),
            result=AuditResult.SUCCESS if report.passed else AuditResult.FAILURE,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "run_type": run_type.value,
                "status": run_status.value,
                "discrepancy_count": len(report.discrepancies),
            },
        )
        await session.commit()
        return run

    @staticmethod
    async def list_reconciliations(
        session: AsyncSession,
        *,
        cursor: str | None = None,
        limit: int = 20,
    ) -> PaginatedReconciliations:
        stmt = select(ReconciliationRun)
        if cursor is not None:
            cursor_started_at, cursor_id = decode_cursor(cursor)
            stmt = stmt.where(
                tuple_(ReconciliationRun.started_at, ReconciliationRun.id)
                < (cursor_started_at, cursor_id)
            )
        stmt = stmt.order_by(
            ReconciliationRun.started_at.desc(), ReconciliationRun.id.desc()
        ).limit(limit + 1)

        rows = list((await session.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        next_cursor = (
            encode_cursor(page_rows[-1].started_at, page_rows[-1].id)
            if has_more and page_rows
            else None
        )
        return PaginatedReconciliations(
            items=[ReconciliationRunResponse.from_orm_run(r) for r in page_rows],
            pagination=PaginationMeta(limit=limit, next_cursor=next_cursor, has_more=has_more),
        )

    @staticmethod
    async def get_reconciliation(session: AsyncSession, *, run_id: UUID) -> ReconciliationRun:
        run = (
            await session.execute(select(ReconciliationRun).where(ReconciliationRun.id == run_id))
        ).scalar_one_or_none()
        if run is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Reconciliation run not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return run

    @staticmethod
    async def list_audit_logs(
        session: AsyncSession,
        *,
        actor_id: UUID | None = None,
        action: str | None = None,
        target_type: str | None = None,
        result: AuditResult | None = None,
        request_id: UUID | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> PaginatedAuditLogs:
        conditions: list[Any] = []
        if actor_id is not None:
            conditions.append(AuditLog.actor_id == actor_id)
        if action is not None:
            conditions.append(AuditLog.action == action)
        if target_type is not None:
            conditions.append(AuditLog.target_type == target_type)
        if result is not None:
            conditions.append(AuditLog.result == result.value)
        if request_id is not None:
            conditions.append(AuditLog.request_id == request_id)

        start_utc, end_utc = vientiane_date_range_to_utc(from_date, to_date)
        if start_utc is not None:
            conditions.append(AuditLog.created_at >= start_utc)
        if end_utc is not None:
            conditions.append(AuditLog.created_at < end_utc)

        if cursor is not None:
            cursor_created_at, cursor_id = decode_cursor(cursor)
            conditions.append(
                tuple_(AuditLog.created_at, AuditLog.id) < (cursor_created_at, cursor_id)
            )

        stmt = select(AuditLog)
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)

        rows = list((await session.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        next_cursor = (
            encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
            if has_more and page_rows
            else None
        )
        return PaginatedAuditLogs(
            items=[AuditLogEntry.from_orm_audit(entry) for entry in page_rows],
            pagination=PaginationMeta(limit=limit, next_cursor=next_cursor, has_more=has_more),
        )
