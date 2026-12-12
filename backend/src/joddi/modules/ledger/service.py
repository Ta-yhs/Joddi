"""Double-entry ledger posting service and invariant verifier (SRS Principle #1 & Section 5)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from fastapi import status
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import CurrencyCode, LedgerSide, TransactionStatus
from joddi.core.errors import AppError, ErrorCode
from joddi.modules.accounts.models import Account
from joddi.modules.ledger.models import GLAccount, JournalEntry, LedgerEntry
from joddi.modules.transactions.models import Transaction


@dataclass(frozen=True)
class PostingLine:
    """Single immutable DEBIT or CREDIT line destined for ledger_entries."""

    side: LedgerSide
    amount: Decimal
    currency_code: CurrencyCode
    account_id: UUID | None = None
    gl_account_id: UUID | None = None


@dataclass(frozen=True)
class InvariantReport:
    """Result of verifying ledger invariants I-1, I-2, I-3 and orphan ledger lines."""

    passed: bool
    checks_summary: dict[str, object]
    discrepancies: list[dict[str, object]] = field(default_factory=list)


class LedgerPostingService:
    """Sole writer of journal_entries, ledger_entries, and accounts.ledger_balance."""

    @staticmethod
    async def lock_accounts_in_order(
        session: AsyncSession, account_ids: Sequence[UUID]
    ) -> dict[UUID, Account]:
        """Acquire FOR NO KEY UPDATE locks in ascending account.id order (CON-1, CON-2).

        Uses PostgreSQL FOR NO KEY UPDATE (key_share=True) to strictly serialize all balance
        writes while allowing non-blocking FK FOR KEY SHARE references on immutable PKs.
        """
        ordered_ids = sorted(set(account_ids))
        if not ordered_ids:
            return {}

        stmt = (
            select(Account)
            .where(Account.id.in_(ordered_ids))
            .order_by(Account.id.asc())
            .with_for_update(key_share=True)
        )
        result = await session.execute(stmt)
        accounts = result.scalars().all()
        return {acc.id: acc for acc in accounts}

    @staticmethod
    async def get_gl_account(session: AsyncSession, code: str) -> GLAccount:
        """Load a canonical Chart of Accounts GL account (e.g. 1000-THB, 2000-THB)."""
        result = await session.execute(select(GLAccount).where(GLAccount.code == code))
        gl_account = result.scalar_one_or_none()
        if gl_account is None:
            raise AppError(
                code=ErrorCode.INTERNAL_SERVER_ERROR,
                message=f"Chart of Accounts entry '{code}' is missing.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        return gl_account

    @staticmethod
    def _validate_lines(lines: Sequence[PostingLine]) -> None:
        if len(lines) < 2:
            raise ValueError("A journal entry requires at least two ledger lines.")

        debits_by_ccy: dict[CurrencyCode, Decimal] = defaultdict(lambda: Decimal("0"))
        credits_by_ccy: dict[CurrencyCode, Decimal] = defaultdict(lambda: Decimal("0"))

        for line in lines:
            if line.amount <= 0:
                raise ValueError("Ledger line amount must be strictly positive.")
            has_acc = line.account_id is not None
            has_gl = line.gl_account_id is not None
            if has_acc == has_gl:
                raise ValueError("Ledger line must reference exactly one of account_id or gl_id.")

            if line.side == LedgerSide.DEBIT:
                debits_by_ccy[line.currency_code] += line.amount
            else:
                credits_by_ccy[line.currency_code] += line.amount

        all_currencies = set(debits_by_ccy) | set(credits_by_ccy)
        for ccy in all_currencies:
            if debits_by_ccy[ccy] != credits_by_ccy[ccy]:
                raise ValueError(
                    f"Unbalanced journal for {ccy.value}: "
                    f"DEBIT={debits_by_ccy[ccy]} CREDIT={credits_by_ccy[ccy]}"
                )

    @staticmethod
    async def _persist_ledger_lines(session: AsyncSession, entries: Sequence[LedgerEntry]) -> None:
        """Persist ledger lines sequentially (isolated seam for FIT-5 mid-posting fault tests)."""
        for entry in entries:
            session.add(entry)
            await session.flush()

    @classmethod
    async def post_journal(
        cls,
        session: AsyncSession,
        *,
        transaction_id: UUID,
        description: str,
        lines: Sequence[PostingLine],
        locked_accounts: Mapping[UUID, Account],
        reversed_journal_id: UUID | None = None,
    ) -> JournalEntry:
        """Post balanced journal + ledger lines and update customer balances within caller's TX."""
        cls._validate_lines(lines)

        journal = JournalEntry(
            transaction_id=transaction_id,
            reversed_journal_id=reversed_journal_id,
            description=description,
        )
        session.add(journal)
        await session.flush()

        ledger_rows = [
            LedgerEntry(
                journal_entry_id=journal.id,
                account_id=line.account_id,
                gl_account_id=line.gl_account_id,
                side=line.side.value,
                amount=line.amount,
                currency_code=line.currency_code.value,
            )
            for line in lines
        ]
        await cls._persist_ledger_lines(session, ledger_rows)

        # Update customer account balances exclusively here (Architectural Principle #1)
        for line in lines:
            if line.account_id is None:
                continue
            account = locked_accounts.get(line.account_id)
            if account is None:
                raise RuntimeError(f"Account {line.account_id} was not locked before posting.")

            if line.side == LedgerSide.CREDIT:
                account.ledger_balance += line.amount
            else:
                if account.ledger_balance < line.amount:
                    raise AppError(
                        code=ErrorCode.INSUFFICIENT_FUNDS,
                        message="Source account does not have sufficient balance.",
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        details={
                            "account_id": str(account.id),
                            "currency_code": account.currency_code,
                        },
                    )
                account.ledger_balance -= line.amount

        await session.flush()
        return journal

    @staticmethod
    async def verify_ledger_invariants(session: AsyncSession) -> InvariantReport:
        """Verify Invariants I-1, I-2, I-3 and absence of orphan non-COMPLETED ledger lines."""
        discrepancies: list[dict[str, object]] = []

        # I-1: Every journal entry balances per currency (SUM(DEBIT) = SUM(CREDIT))
        debit_expr = func.coalesce(
            func.sum(case((LedgerEntry.side == LedgerSide.DEBIT.value, LedgerEntry.amount))),
            Decimal("0"),
        )
        credit_expr = func.coalesce(
            func.sum(case((LedgerEntry.side == LedgerSide.CREDIT.value, LedgerEntry.amount))),
            Decimal("0"),
        )
        checked_journals_subq = (
            select(LedgerEntry.journal_entry_id, LedgerEntry.currency_code)
            .group_by(LedgerEntry.journal_entry_id, LedgerEntry.currency_code)
            .subquery()
        )
        checked_journals = int(
            (
                await session.execute(select(func.count()).select_from(checked_journals_subq))
            ).scalar_one()
            or 0
        )
        i1_rows = (
            await session.execute(
                select(
                    LedgerEntry.journal_entry_id,
                    LedgerEntry.currency_code,
                    debit_expr.label("total_debit"),
                    credit_expr.label("total_credit"),
                )
                .group_by(LedgerEntry.journal_entry_id, LedgerEntry.currency_code)
                .having(debit_expr != credit_expr)
            )
        ).all()

        i1_failed = 0
        for row in i1_rows:
            i1_failed += 1
            discrepancies.append(
                {
                    "invariant": "I-1",
                    "journal_entry_id": str(row.journal_entry_id),
                    "currency_code": row.currency_code,
                    "total_debit": str(row.total_debit),
                    "total_credit": str(row.total_credit),
                }
            )

        # I-2: Every customer account's stored ledger_balance == SUM(CREDIT) - SUM(DEBIT)
        net_credit_subq = (
            select(
                LedgerEntry.account_id.label("account_id"),
                (
                    func.coalesce(
                        func.sum(
                            case((LedgerEntry.side == LedgerSide.CREDIT.value, LedgerEntry.amount))
                        ),
                        Decimal("0"),
                    )
                    - func.coalesce(
                        func.sum(
                            case((LedgerEntry.side == LedgerSide.DEBIT.value, LedgerEntry.amount))
                        ),
                        Decimal("0"),
                    )
                ).label("computed_balance"),
            )
            .where(LedgerEntry.account_id.is_not(None))
            .group_by(LedgerEntry.account_id)
            .subquery()
        )
        checked_accounts = int(
            (await session.execute(select(func.count(Account.id)))).scalar_one() or 0
        )
        computed_col = func.coalesce(net_credit_subq.c.computed_balance, Decimal("0"))
        i2_rows = (
            await session.execute(
                select(
                    Account.id,
                    Account.currency_code,
                    Account.ledger_balance,
                    computed_col.label("computed_balance"),
                )
                .outerjoin(net_credit_subq, Account.id == net_credit_subq.c.account_id)
                .where(Account.ledger_balance != computed_col)
            )
        ).all()

        i2_failed = 0
        for row in i2_rows:
            i2_failed += 1
            discrepancies.append(
                {
                    "invariant": "I-2",
                    "account_id": str(row.id),
                    "currency_code": row.currency_code,
                    "stored_balance": str(row.ledger_balance),
                    "computed_balance": str(row.computed_balance),
                }
            )

        # I-3: Per currency, net debit across all GL accounts == SUM(accounts.ledger_balance)
        gl_net_expr = func.coalesce(
            func.sum(case((LedgerEntry.side == LedgerSide.DEBIT.value, LedgerEntry.amount))),
            Decimal("0"),
        ) - func.coalesce(
            func.sum(case((LedgerEntry.side == LedgerSide.CREDIT.value, LedgerEntry.amount))),
            Decimal("0"),
        )

        gl_total_by_ccy = {
            str(r.currency_code): (r.gl_total_net or Decimal("0"))
            for r in (
                await session.execute(
                    select(
                        LedgerEntry.currency_code,
                        gl_net_expr.label("gl_total_net"),
                    )
                    .where(LedgerEntry.gl_account_id.is_not(None))
                    .group_by(LedgerEntry.currency_code)
                )
            ).all()
        }
        gl_1000_by_ccy = {
            str(r.currency_code): (r.gl_net or Decimal("0"))
            for r in (
                await session.execute(
                    select(
                        LedgerEntry.currency_code,
                        gl_net_expr.label("gl_net"),
                    )
                    .join(GLAccount, LedgerEntry.gl_account_id == GLAccount.id)
                    .where(GLAccount.code.like("1000-%"))
                    .group_by(LedgerEntry.currency_code)
                )
            ).all()
        }
        cust_sum_by_ccy = {
            str(r.currency_code): (r.cust_sum or Decimal("0"))
            for r in (
                await session.execute(
                    select(
                        Account.currency_code,
                        func.coalesce(func.sum(Account.ledger_balance), Decimal("0")).label(
                            "cust_sum"
                        ),
                    ).group_by(Account.currency_code)
                )
            ).all()
        }

        i3_currencies: dict[str, dict[str, str]] = {}
        i3_passed = True
        for ccy in CurrencyCode:
            gl_total_net: Decimal = gl_total_by_ccy.get(ccy.value, Decimal("0"))
            gl_1000_net: Decimal = gl_1000_by_ccy.get(ccy.value, Decimal("0"))
            cust_sum: Decimal = cust_sum_by_ccy.get(ccy.value, Decimal("0"))

            delta = gl_total_net - cust_sum
            i3_currencies[ccy.value] = {
                "gl_1000_net": str(gl_1000_net),
                "gl_total_net": str(gl_total_net),
                "customer_sum": str(cust_sum),
                "delta": str(delta),
            }
            if delta != 0:
                i3_passed = False
                discrepancies.append(
                    {
                        "invariant": "I-3",
                        "currency_code": ccy.value,
                        "gl_1000_net": str(gl_1000_net),
                        "gl_total_net": str(gl_total_net),
                        "customer_sum": str(cust_sum),
                        "delta": str(delta),
                    }
                )

        # Orphan check: no ledger lines for transactions whose status is not COMPLETED/REVERSED
        valid_posted_statuses = (
            TransactionStatus.COMPLETED.value,
            TransactionStatus.REVERSED.value,
        )
        orphan_count_raw = (
            await session.execute(
                select(func.count(LedgerEntry.id))
                .join(JournalEntry, LedgerEntry.journal_entry_id == JournalEntry.id)
                .join(Transaction, JournalEntry.transaction_id == Transaction.id)
                .where(Transaction.status.not_in(valid_posted_statuses))
            )
        ).scalar_one()
        orphan_count = int(orphan_count_raw or 0)
        if orphan_count > 0:
            discrepancies.append(
                {"invariant": "NON_COMPLETED_ORPHAN_LINES", "orphan_count": orphan_count}
            )

        checks_summary: dict[str, object] = {
            "I1_journal_balance": {
                "passed": i1_failed == 0,
                "checked_journals": checked_journals,
                "failed_count": i1_failed,
            },
            "I2_account_balance_consistency": {
                "passed": i2_failed == 0,
                "checked_accounts": checked_accounts,
                "failed_count": i2_failed,
            },
            "I3_system_conservation": {
                "passed": i3_passed,
                "currencies": i3_currencies,
            },
            "non_completed_orphan_lines": {
                "passed": orphan_count == 0,
                "orphan_count": orphan_count,
            },
        }
        return InvariantReport(
            passed=len(discrepancies) == 0,
            checks_summary=checks_summary,
            discrepancies=discrepancies,
        )
