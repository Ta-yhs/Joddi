"""Deterministic, idempotent demo seed script for Joddi Lite (AC-10).

Creates:
  - 3 demo users (Somchai, Nattapong, Joddi Admin)
  - 5 accounts (Somchai: THB/USD/LAK, Nattapong: THB/USD)
  - ~69 transactions spread over the last 4 months across all 7 categories
    (SALARY, FOOD, TRANSPORT, SHOPPING, BILLS, TRANSFER, OTHER), including
    internal transfers and 1 admin compensating REVERSAL
  - Every monetary movement posts through LedgerPostingService.post_journal
    and finishes with LedgerPostingService.verify_ledger_invariants().
"""

from __future__ import annotations

import asyncio
import random
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import joddi.core.models  # noqa: F401
from joddi.core.config import get_settings
from joddi.core.database import dispose_engine, get_session_factory
from joddi.core.enums import (
    AccountStatus,
    AuditResult,
    CurrencyCode,
    LanguageCode,
    LedgerSide,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
    UserRole,
    UserStatus,
)
from joddi.core.money import format_monetary_amount
from joddi.core.security import hash_password, mask_account_number
from joddi.modules.accounts.models import Account
from joddi.modules.accounts.service import _compute_luhn_check_digit
from joddi.modules.audit.service import AuditService
from joddi.modules.identity.models import User
from joddi.modules.ledger.models import GLAccount, JournalEntry, LedgerEntry
from joddi.modules.ledger.service import LedgerPostingService, PostingLine
from joddi.modules.transactions.models import Transaction

SEED_VALUE = 20261125

DEMO_CUSTOMER_EMAIL = "somchai@joddi.demo"
DEMO_PEER_EMAIL = "nattapong@joddi.demo"
DEMO_ADMIN_EMAIL = "admin@joddi.demo"

DEMO_CUSTOMER_PASSWORD = "DemoCustomer!2026"  # noqa: S105
DEMO_ADMIN_PASSWORD = "DemoAdmin!2026"  # noqa: S105

_CURRENCY_PREFIX: dict[CurrencyCode, str] = {
    CurrencyCode.LAK: "10",
    CurrencyCode.THB: "20",
    CurrencyCode.USD: "30",
}


@dataclass(frozen=True)
class PlannedPosting:
    """Chronologically ordered demo transaction plan."""

    timestamp: datetime
    txn_type: TransactionType
    currency: CurrencyCode
    amount: Decimal
    category: TransactionCategory
    memo: str
    initiated_by_key: str
    source_key: str | None = None
    dest_key: str | None = None
    tag: str | None = None


def _deterministic_account_number(rng: random.Random, currency: CurrencyCode) -> str:
    prefix = _CURRENCY_PREFIX[currency]
    body = f"{rng.randint(1_000_000, 9_999_999):07d}"  # noqa: S311
    base = f"{prefix}{body}"
    return f"{base}{_compute_luhn_check_digit(base)}"


def _quantize(value: Decimal, currency: CurrencyCode) -> Decimal:
    if currency == CurrencyCode.LAK:
        return value.quantize(Decimal("1"))
    return value.quantize(Decimal("0.01"))


def _build_posting_plan(rng: random.Random, now: datetime) -> list[PlannedPosting]:
    """Generate ~68 realistic transactions across the last 4 months."""
    events: list[PlannedPosting] = []

    def at_days_ago(days_ago: int, hour_offset: int = 0) -> datetime:
        minute = rng.randint(5, 54)  # noqa: S311
        hour = (9 + hour_offset) % 21 + 1
        return (now - timedelta(days=days_ago)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )

    # 4 monthly cycles: roughly 112, 82, 52, 22 days ago
    month_anchors = [112, 82, 52, 22]

    thb_spend_templates: list[tuple[TransactionCategory, str, int, int]] = [
        (TransactionCategory.FOOD, "Lunch at Sukhumvit Kitchen", 180, 460),
        (TransactionCategory.FOOD, "Coffee & Bakery — Ari Roasters", 145, 320),
        (TransactionCategory.TRANSPORT, "BTS Skytrain & Grab Ride", 120, 420),
        (TransactionCategory.BILLS, "MEA Electricity & Fiber Internet", 1450, 2480),
        (TransactionCategory.SHOPPING, "Home & Tech Accessories", 950, 3200),
        (TransactionCategory.OTHER, "Gym Membership & Pharmacy", 650, 1450),
    ]

    usd_spend_templates: list[tuple[TransactionCategory, str, int, int]] = [
        (TransactionCategory.BILLS, "Cloud Hosting & SaaS Tools", 29, 78),
        (TransactionCategory.SHOPPING, "Online Books & Dev Gear", 38, 125),
        (TransactionCategory.FOOD, "International Dining & Coffee", 18, 54),
    ]

    lak_spend_templates: list[tuple[TransactionCategory, str, int, int]] = [
        (TransactionCategory.FOOD, "Vientiane Riverside Dinner", 180_000, 420_000),
        (TransactionCategory.TRANSPORT, "Fuel & Local Taxi", 150_000, 360_000),
        (TransactionCategory.BILLS, "Mobile Postpaid & Utilities", 240_000, 520_000),
        (TransactionCategory.OTHER, "Weekend Market & Sundries", 120_000, 290_000),
    ]

    for m_idx, anchor in enumerate(month_anchors):
        # 1. Monthly SALARY deposits for Somchai (THB, USD, LAK)
        events.append(
            PlannedPosting(
                timestamp=at_days_ago(anchor, 1),
                txn_type=TransactionType.DEPOSIT,
                currency=CurrencyCode.THB,
                amount=_quantize(Decimal("48500.00"), CurrencyCode.THB),
                category=TransactionCategory.SALARY,
                memo=f"Monthly Salary — Month {m_idx + 1}",
                initiated_by_key="somchai",
                dest_key="somchai_thb",
            )
        )
        events.append(
            PlannedPosting(
                timestamp=at_days_ago(anchor - 1, 2),
                txn_type=TransactionType.DEPOSIT,
                currency=CurrencyCode.USD,
                amount=_quantize(Decimal("1250.00"), CurrencyCode.USD),
                category=TransactionCategory.SALARY,
                memo=f"Consulting Retainer — Month {m_idx + 1}",
                initiated_by_key="somchai",
                dest_key="somchai_usd",
            )
        )
        events.append(
            PlannedPosting(
                timestamp=at_days_ago(anchor - 2, 3),
                txn_type=TransactionType.DEPOSIT,
                currency=CurrencyCode.LAK,
                amount=_quantize(Decimal("14000000"), CurrencyCode.LAK),
                category=TransactionCategory.SALARY,
                memo=f"Regional Allowance — Month {m_idx + 1}",
                initiated_by_key="somchai",
                dest_key="somchai_lak",
            )
        )

        # Seed Nattapong with salary deposits on months 1 and 3 so return transfers stay funded
        if m_idx in (0, 2):
            events.append(
                PlannedPosting(
                    timestamp=at_days_ago(anchor, 4),
                    txn_type=TransactionType.DEPOSIT,
                    currency=CurrencyCode.THB,
                    amount=_quantize(Decimal("36000.00"), CurrencyCode.THB),
                    category=TransactionCategory.SALARY,
                    memo=f"Nattapong Payroll Deposit #{m_idx + 1}",
                    initiated_by_key="nattapong",
                    dest_key="nattapong_thb",
                )
            )
            events.append(
                PlannedPosting(
                    timestamp=at_days_ago(anchor - 1, 5),
                    txn_type=TransactionType.DEPOSIT,
                    currency=CurrencyCode.USD,
                    amount=_quantize(Decimal("900.00"), CurrencyCode.USD),
                    category=TransactionCategory.SALARY,
                    memo=f"Nattapong USD Payout #{m_idx + 1}",
                    initiated_by_key="nattapong",
                    dest_key="nattapong_usd",
                )
            )

        # 2. Somchai THB spending withdrawals (6 per month = 24)
        for s_idx, (cat, memo, low, high) in enumerate(thb_spend_templates):
            day_offset = anchor - 3 - s_idx * 3
            raw_amt = Decimal(rng.randint(low, high)) + Decimal(  # noqa: S311
                rng.choice(["0.00", "0.25", "0.50", "0.75"])  # noqa: S311
            )
            tag = "reverse_target" if (m_idx == 2 and cat == TransactionCategory.SHOPPING) else None
            events.append(
                PlannedPosting(
                    timestamp=at_days_ago(max(day_offset, 3), s_idx + 2),
                    txn_type=TransactionType.WITHDRAWAL,
                    currency=CurrencyCode.THB,
                    amount=_quantize(raw_amt, CurrencyCode.THB),
                    category=cat,
                    memo=memo if tag is None else "Duplicate POS Charge — Tech Store",
                    initiated_by_key="somchai",
                    source_key="somchai_thb",
                    tag=tag,
                )
            )

        # 3. Somchai USD spending withdrawals (3 per month = 12)
        for s_idx, (cat, memo, low, high) in enumerate(usd_spend_templates):
            day_offset = anchor - 5 - s_idx * 6
            cents = Decimal(rng.choice(["0.00", "0.49", "0.95", "0.99"]))  # noqa: S311
            raw_amt = Decimal(rng.randint(low, high)) + cents  # noqa: S311
            events.append(
                PlannedPosting(
                    timestamp=at_days_ago(max(day_offset, 4), s_idx + 4),
                    txn_type=TransactionType.WITHDRAWAL,
                    currency=CurrencyCode.USD,
                    amount=_quantize(raw_amt, CurrencyCode.USD),
                    category=cat,
                    memo=memo,
                    initiated_by_key="somchai",
                    source_key="somchai_usd",
                )
            )

        # 4. Somchai LAK spending withdrawals (3 per month = 12, rotating 4 templates)
        for s_idx in range(3):
            cat, memo, low, high = lak_spend_templates[(m_idx + s_idx) % len(lak_spend_templates)]
            day_offset = anchor - 4 - s_idx * 5
            raw_amt = Decimal(rng.randrange(low, high + 1, 10_000))  # noqa: S311
            events.append(
                PlannedPosting(
                    timestamp=at_days_ago(max(day_offset, 3), s_idx + 3),
                    txn_type=TransactionType.WITHDRAWAL,
                    currency=CurrencyCode.LAK,
                    amount=_quantize(raw_amt, CurrencyCode.LAK),
                    category=cat,
                    memo=memo,
                    initiated_by_key="somchai",
                    source_key="somchai_lak",
                )
            )

        # 5. Internal transfers between Somchai & Nattapong
        events.append(
            PlannedPosting(
                timestamp=at_days_ago(max(anchor - 11, 2), 6),
                txn_type=TransactionType.TRANSFER,
                currency=CurrencyCode.THB,
                amount=_quantize(
                    Decimal(rng.choice(["1500.00", "2250.00", "3100.00"])), CurrencyCode.THB
                ),  # noqa: S311
                category=TransactionCategory.TRANSFER,
                memo=f"Shared dinner & studio split #{m_idx + 1}",
                initiated_by_key="somchai",
                source_key="somchai_thb",
                dest_key="nattapong_thb",
            )
        )
        if m_idx in (1, 3):
            events.append(
                PlannedPosting(
                    timestamp=at_days_ago(max(anchor - 15, 2), 7),
                    txn_type=TransactionType.TRANSFER,
                    currency=CurrencyCode.THB,
                    amount=_quantize(Decimal("1200.00"), CurrencyCode.THB),
                    category=TransactionCategory.TRANSFER,
                    memo="Concert ticket reimbursement",
                    initiated_by_key="nattapong",
                    source_key="nattapong_thb",
                    dest_key="somchai_thb",
                )
            )
            events.append(
                PlannedPosting(
                    timestamp=at_days_ago(max(anchor - 16, 2), 8),
                    txn_type=TransactionType.TRANSFER,
                    currency=CurrencyCode.USD,
                    amount=_quantize(Decimal("140.00"), CurrencyCode.USD),
                    category=TransactionCategory.TRANSFER,
                    memo="Shared domain & cloud split",
                    initiated_by_key="somchai",
                    source_key="somchai_usd",
                    dest_key="nattapong_usd",
                )
            )

    events.sort(key=lambda item: item.timestamp)
    return events


async def _print_summary(session: AsyncSession) -> None:
    users = list(
        (
            await session.execute(
                select(User)
                .where(User.email.in_([DEMO_CUSTOMER_EMAIL, DEMO_PEER_EMAIL, DEMO_ADMIN_EMAIL]))
                .order_by(User.email.asc())
            )
        )
        .scalars()
        .all()
    )
    print("\n=== Joddi Lite Demo Seed Summary ===")
    for user in users:
        print(
            f"- {user.display_name} <{user.email}> [{user.role}] (lang={user.preferred_language})"
        )
        accounts = list(
            (
                await session.execute(
                    select(Account)
                    .where(Account.user_id == user.id)
                    .order_by(Account.currency_code.asc())
                )
            )
            .scalars()
            .all()
        )
        for acc in accounts:
            ccy = CurrencyCode(acc.currency_code)
            formatted = format_monetary_amount(acc.ledger_balance, ccy)
            print(f"    * {ccy.value} {acc.account_number} ({acc.status}): {formatted} {ccy.value}")

    cat_rows = (
        await session.execute(
            select(Transaction.category, Transaction.type, func.count(Transaction.id))
            .group_by(Transaction.category, Transaction.type)
            .order_by(Transaction.category.asc(), Transaction.type.asc())
        )
    ).all()
    total_txns = sum(int(r[2]) for r in cat_rows)
    by_cat: Counter[str] = Counter()
    by_type: Counter[str] = Counter()
    for cat, ttype, cnt in cat_rows:
        by_cat[str(cat)] += int(cnt)
        by_type[str(ttype)] += int(cnt)

    print(f"\nTotal transactions: {total_txns}")
    print("  By type    :", dict(sorted(by_type.items())))
    print("  By category:", dict(sorted(by_cat.items())))


async def seed_demo() -> int:
    """Seed deterministic demo data idempotently and verify ledger invariants I-1..I-3."""
    if get_settings().app_env == "production":
        print("Refusing to run demo seed script when APP_ENV=production.", file=sys.stderr)
        return 1
    session_factory = get_session_factory()
    rng = random.Random(SEED_VALUE)  # noqa: S311

    async with session_factory() as session:
        existing_somchai = (
            await session.execute(select(User).where(User.email == DEMO_CUSTOMER_EMAIL))
        ).scalar_one_or_none()

        if existing_somchai is not None:
            print(f"Demo dataset already seeded ({DEMO_CUSTOMER_EMAIL} exists). Skipping inserts.")
        else:
            print("Seeding Joddi Lite deterministic demo dataset...")
            now = datetime.now(UTC)

            # Load canonical Chart of Accounts GL records
            gl_1000: dict[CurrencyCode, GLAccount] = {}
            gl_2000: dict[CurrencyCode, GLAccount] = {}
            for ccy in CurrencyCode:
                gl_1000[ccy] = await LedgerPostingService.get_gl_account(
                    session, f"1000-{ccy.value}"
                )
                gl_2000[ccy] = await LedgerPostingService.get_gl_account(
                    session, f"2000-{ccy.value}"
                )

            # 1. Create 3 demo users
            customer_hash = hash_password(DEMO_CUSTOMER_PASSWORD)
            admin_hash = hash_password(DEMO_ADMIN_PASSWORD)

            somchai = User(
                email=DEMO_CUSTOMER_EMAIL,
                password_hash=customer_hash,
                display_name="Somchai Phommavong",
                role=UserRole.CUSTOMER.value,
                preferred_language=LanguageCode.EN.value,
                timezone="Asia/Vientiane",
                status=UserStatus.ACTIVE.value,
                email_verified_at=now,
            )
            nattapong = User(
                email=DEMO_PEER_EMAIL,
                password_hash=customer_hash,
                display_name="Nattapong Srisuk",
                role=UserRole.CUSTOMER.value,
                preferred_language=LanguageCode.TH.value,
                timezone="Asia/Vientiane",
                status=UserStatus.ACTIVE.value,
                email_verified_at=now,
            )
            admin = User(
                email=DEMO_ADMIN_EMAIL,
                password_hash=admin_hash,
                display_name="Joddi Admin",
                role=UserRole.ADMIN.value,
                preferred_language=LanguageCode.EN.value,
                timezone="Asia/Vientiane",
                status=UserStatus.ACTIVE.value,
                email_verified_at=now,
            )
            session.add_all([somchai, nattapong, admin])
            await session.flush()

            users_by_key: dict[str, User] = {
                "somchai": somchai,
                "nattapong": nattapong,
                "admin": admin,
            }

            # 2. Open 5 customer accounts (Somchai: THB/USD/LAK, Nattapong: THB/USD)
            account_specs: list[tuple[str, User, CurrencyCode]] = [
                ("somchai_thb", somchai, CurrencyCode.THB),
                ("somchai_usd", somchai, CurrencyCode.USD),
                ("somchai_lak", somchai, CurrencyCode.LAK),
                ("nattapong_thb", nattapong, CurrencyCode.THB),
                ("nattapong_usd", nattapong, CurrencyCode.USD),
            ]
            accounts_by_key: dict[str, Account] = {}
            used_numbers: set[str] = set()
            for key, owner, ccy in account_specs:
                acc_num = _deterministic_account_number(rng, ccy)
                while acc_num in used_numbers:
                    acc_num = _deterministic_account_number(rng, ccy)
                used_numbers.add(acc_num)
                acc = Account(
                    user_id=owner.id,
                    parent_gl_account_id=gl_2000[ccy].id,
                    account_number=acc_num,
                    currency_code=ccy.value,
                    status=AccountStatus.ACTIVE.value,
                    ledger_balance=Decimal("0.0000"),
                )
                session.add(acc)
                accounts_by_key[key] = acc

            await session.flush()

            # Acquire locks on all demo accounts in canonical ascending ID order
            all_ids: list[UUID] = [a.id for a in accounts_by_key.values()]
            locked_accounts = await LedgerPostingService.lock_accounts_in_order(session, all_ids)

            # 3. Post 4 months of transactions strictly via LedgerPostingService.post_journal
            plan = _build_posting_plan(rng, now)
            reverse_target_txn: Transaction | None = None
            reverse_target_journal: JournalEntry | None = None

            for item in plan:
                initiator = users_by_key[item.initiated_by_key]
                src_acc = accounts_by_key[item.source_key] if item.source_key else None
                dst_acc = accounts_by_key[item.dest_key] if item.dest_key else None

                txn = Transaction(
                    type=item.txn_type.value,
                    status=TransactionStatus.COMPLETED.value,
                    source_account_id=src_acc.id if src_acc else None,
                    destination_account_id=dst_acc.id if dst_acc else None,
                    amount=item.amount,
                    currency_code=item.currency.value,
                    category=item.category.value,
                    initiated_by_user_id=initiator.id,
                    memo=item.memo,
                    created_at=item.timestamp,
                    completed_at=item.timestamp,
                )
                session.add(txn)
                await session.flush()

                if item.txn_type == TransactionType.DEPOSIT:
                    assert dst_acc is not None  # noqa: S101
                    lines = [
                        PostingLine(
                            side=LedgerSide.DEBIT,
                            amount=item.amount,
                            currency_code=item.currency,
                            gl_account_id=gl_1000[item.currency].id,
                        ),
                        PostingLine(
                            side=LedgerSide.CREDIT,
                            amount=item.amount,
                            currency_code=item.currency,
                            account_id=dst_acc.id,
                        ),
                    ]
                    desc = f"Simulated deposit to {mask_account_number(dst_acc.account_number)}"
                elif item.txn_type == TransactionType.WITHDRAWAL:
                    assert src_acc is not None  # noqa: S101
                    lines = [
                        PostingLine(
                            side=LedgerSide.DEBIT,
                            amount=item.amount,
                            currency_code=item.currency,
                            account_id=src_acc.id,
                        ),
                        PostingLine(
                            side=LedgerSide.CREDIT,
                            amount=item.amount,
                            currency_code=item.currency,
                            gl_account_id=gl_1000[item.currency].id,
                        ),
                    ]
                    desc = (
                        f"Simulated withdrawal from {mask_account_number(src_acc.account_number)}"
                    )
                else:
                    assert src_acc is not None and dst_acc is not None  # noqa: S101
                    lines = [
                        PostingLine(
                            side=LedgerSide.DEBIT,
                            amount=item.amount,
                            currency_code=item.currency,
                            account_id=src_acc.id,
                        ),
                        PostingLine(
                            side=LedgerSide.CREDIT,
                            amount=item.amount,
                            currency_code=item.currency,
                            account_id=dst_acc.id,
                        ),
                    ]
                    desc = (
                        f"Transfer {mask_account_number(src_acc.account_number)} -> "
                        f"{mask_account_number(dst_acc.account_number)}"
                    )

                journal = await LedgerPostingService.post_journal(
                    session,
                    transaction_id=txn.id,
                    description=desc,
                    lines=lines,
                    locked_accounts=locked_accounts,
                )

                if item.tag == "reverse_target":
                    reverse_target_txn = txn
                    reverse_target_journal = journal

            # 4. Post 1 Admin Compensating REVERSAL
            if reverse_target_txn is not None and reverse_target_journal is not None:
                orig_lines = list(
                    (
                        await session.execute(
                            select(LedgerEntry).where(
                                LedgerEntry.journal_entry_id == reverse_target_journal.id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                mirrored = [
                    PostingLine(
                        side=(
                            LedgerSide.CREDIT
                            if line.side == LedgerSide.DEBIT.value
                            else LedgerSide.DEBIT
                        ),
                        amount=line.amount,
                        currency_code=CurrencyCode(line.currency_code),
                        account_id=line.account_id,
                        gl_account_id=line.gl_account_id,
                    )
                    for line in orig_lines
                ]
                reversal_reason = "Duplicate merchant charge reversed by demo admin"
                reversal_time = reverse_target_txn.created_at + timedelta(hours=18)

                reversal_txn = Transaction(
                    type=TransactionType.REVERSAL.value,
                    status=TransactionStatus.COMPLETED.value,
                    source_account_id=reverse_target_txn.destination_account_id,
                    destination_account_id=reverse_target_txn.source_account_id,
                    amount=reverse_target_txn.amount,
                    currency_code=reverse_target_txn.currency_code,
                    category=reverse_target_txn.category,
                    reversed_transaction_id=reverse_target_txn.id,
                    initiated_by_user_id=admin.id,
                    memo=f"Reversal of {reverse_target_txn.id}",
                    reversal_reason=reversal_reason,
                    created_at=reversal_time,
                    completed_at=reversal_time,
                )
                session.add(reversal_txn)
                reverse_target_txn.status = TransactionStatus.REVERSED.value
                reverse_target_txn.reversal_reason = reversal_reason
                await session.flush()

                await LedgerPostingService.post_journal(
                    session,
                    transaction_id=reversal_txn.id,
                    reversed_journal_id=reverse_target_journal.id,
                    description=f"Compensating reversal of txn {reverse_target_txn.id}",
                    lines=mirrored,
                    locked_accounts=locked_accounts,
                )

                await AuditService.log_event(
                    session,
                    actor_id=admin.id,
                    actor_role=admin.role,
                    action="REVERSE_TXN",
                    target_type="transaction",
                    target_id=str(reverse_target_txn.id),
                    result=AuditResult.SUCCESS,
                    request_id=uuid4(),
                    source_ip="127.0.0.1",
                    details={
                        "original_transaction_id": str(reverse_target_txn.id),
                        "reversal_transaction_id": str(reversal_txn.id),
                        "reason": reversal_reason,
                    },
                )

            await AuditService.log_event(
                session,
                actor_id=admin.id,
                actor_role=admin.role,
                action="DEMO_SEED_COMPLETED",
                target_type="system",
                target_id="joddi_demo",
                result=AuditResult.SUCCESS,
                request_id=uuid4(),
                source_ip="127.0.0.1",
                details={"seed": SEED_VALUE, "planned_transactions": len(plan)},
            )

            await session.commit()
            print("Demo dataset committed successfully.")

        # Always verify ledger invariants I-1..I-3 before exiting
        report = await LedgerPostingService.verify_ledger_invariants(session)
        await _print_summary(session)
        print("\n=== Ledger Invariant Verification (I-1..I-3) ===")
        print(f"Passed: {report.passed}")
        for key, val in report.checks_summary.items():
            print(f"  - {key}: {val}")
        if not report.passed:
            print("Discrepancies:", report.discrepancies, file=sys.stderr)
            return 1
        return 0


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    async def _run() -> int:
        try:
            return await seed_demo()
        finally:
            await dispose_engine()

    code = asyncio.run(_run())
    raise SystemExit(code)


if __name__ == "__main__":
    main()
