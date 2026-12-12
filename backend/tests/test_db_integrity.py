"""Live PostgreSQL integrity tests: FIT-7 immutability, deferred balance triggers, constraints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import (
    AccountStatus,
    AIMessageRole,
    AIToolOutcome,
    AuditResult,
    CurrencyCode,
    IdempotencyStatus,
    LanguageCode,
    LedgerSide,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
    UserRole,
)
from joddi.core.models import (
    Account,
    AIConversation,
    AIMessage,
    AIToolCall,
    AuditLog,
    GLAccount,
    IdempotencyKey,
    JournalEntry,
    LedgerEntry,
    Transaction,
    User,
)


async def _get_gl_account(session: AsyncSession, code: str) -> GLAccount:
    result = await session.execute(select(GLAccount).where(GLAccount.code == code))
    return result.scalar_one()


async def _create_user_and_account(
    session: AsyncSession,
    currency: CurrencyCode = CurrencyCode.THB,
    balance: Decimal = Decimal("0.0000"),
) -> tuple[User, Account]:
    gl_2000 = await _get_gl_account(session, f"2000-{currency.value}")
    user = User(
        email=f"test-{uuid4().hex}@joddi.local",
        password_hash="$argon2id$v=19$m=65536,t=3,p=4$dummyhash",
        display_name="Test Customer",
        role=UserRole.CUSTOMER.value,
        preferred_language=LanguageCode.EN.value,
    )
    session.add(user)
    await session.flush()

    account = Account(
        user_id=user.id,
        parent_gl_account_id=gl_2000.id,
        account_number=f"20{uuid4().hex[:10]}",
        currency_code=currency.value,
        status=AccountStatus.ACTIVE.value,
        ledger_balance=balance,
    )
    session.add(account)
    await session.flush()
    return user, account


async def _post_balanced_deposit(
    session: AsyncSession,
    user: User,
    account: Account,
    amount: Decimal,
    currency: CurrencyCode = CurrencyCode.THB,
) -> tuple[Transaction, JournalEntry, list[LedgerEntry]]:
    gl_1000 = await _get_gl_account(session, f"1000-{currency.value}")
    txn = Transaction(
        type=TransactionType.DEPOSIT.value,
        status=TransactionStatus.COMPLETED.value,
        source_account_id=None,
        destination_account_id=account.id,
        amount=amount,
        currency_code=currency.value,
        category=TransactionCategory.SALARY.value,
        initiated_by_user_id=user.id,
        memo="Simulated deposit for integrity test",
        completed_at=datetime.now(UTC),
    )
    session.add(txn)
    await session.flush()

    journal = JournalEntry(
        transaction_id=txn.id,
        description="Simulated deposit posting",
    )
    session.add(journal)
    await session.flush()

    debit_line = LedgerEntry(
        journal_entry_id=journal.id,
        gl_account_id=gl_1000.id,
        account_id=None,
        side=LedgerSide.DEBIT.value,
        amount=amount,
        currency_code=currency.value,
    )
    credit_line = LedgerEntry(
        journal_entry_id=journal.id,
        account_id=account.id,
        gl_account_id=None,
        side=LedgerSide.CREDIT.value,
        amount=amount,
        currency_code=currency.value,
    )
    session.add_all([debit_line, credit_line])
    account.ledger_balance += amount
    await session.commit()
    return txn, journal, [debit_line, credit_line]


# -----------------------------------------------------------------------------
# Chart of Accounts Seed Verification
# -----------------------------------------------------------------------------
async def test_canonical_gl_accounts_seeded(app_db_session: AsyncSession) -> None:
    result = await app_db_session.execute(select(GLAccount.code))
    codes = set(result.scalars().all())
    expected = {"1000-LAK", "1000-USD", "1000-THB", "2000-LAK", "2000-USD", "2000-THB"}
    assert expected.issubset(codes)


# -----------------------------------------------------------------------------
# FIT-7: Database-level immutability for journal_entries, ledger_entries, audit_logs
# -----------------------------------------------------------------------------
async def test_fit7_app_role_cannot_update_or_delete_immutable_tables(
    app_db_session: AsyncSession,
) -> None:
    """FIT-7: UPDATE/DELETE on journal_entries, ledger_entries, audit_logs fail as joddi_app."""
    user, account = await _create_user_and_account(app_db_session)
    _, journal, lines = await _post_balanced_deposit(
        app_db_session, user, account, Decimal("500.0000")
    )
    journal_id = journal.id
    line_id = lines[0].id

    audit = AuditLog(
        actor_id=user.id,
        actor_role=UserRole.CUSTOMER.value,
        action="TEST_DEPOSIT",
        target_type="journal_entry",
        target_id=str(journal_id),
        result=AuditResult.SUCCESS.value,
        request_id=uuid4(),
        source_ip="127.0.0.1",
        details={"amount": "500.00"},
    )
    app_db_session.add(audit)
    await app_db_session.commit()
    audit_id = audit.id

    # 1. journal_entries UPDATE & DELETE blocked by privilege layer
    with pytest.raises(ProgrammingError, match="permission denied"):
        await app_db_session.execute(
            update(JournalEntry).where(JournalEntry.id == journal_id).values(description="tampered")
        )
    await app_db_session.rollback()

    with pytest.raises(ProgrammingError, match="permission denied"):
        await app_db_session.execute(delete(JournalEntry).where(JournalEntry.id == journal_id))
    await app_db_session.rollback()

    # 2. ledger_entries UPDATE & DELETE blocked by privilege layer
    with pytest.raises(ProgrammingError, match="permission denied"):
        await app_db_session.execute(
            update(LedgerEntry).where(LedgerEntry.id == line_id).values(amount=Decimal("999.0000"))
        )
    await app_db_session.rollback()

    with pytest.raises(ProgrammingError, match="permission denied"):
        await app_db_session.execute(delete(LedgerEntry).where(LedgerEntry.id == line_id))
    await app_db_session.rollback()

    # 3. audit_logs UPDATE & DELETE blocked by privilege layer
    with pytest.raises(ProgrammingError, match="permission denied"):
        await app_db_session.execute(
            update(AuditLog).where(AuditLog.id == audit_id).values(action="TAMPERED")
        )
    await app_db_session.rollback()

    with pytest.raises(ProgrammingError, match="permission denied"):
        await app_db_session.execute(delete(AuditLog).where(AuditLog.id == audit_id))
    await app_db_session.rollback()


async def test_fit7_immutability_trigger_blocks_even_table_owner(
    app_db_session: AsyncSession,
    migrator_db_session: AsyncSession,
) -> None:
    """FIT-7 Defense-in-depth: BEFORE UPDATE/DELETE trigger blocks even joddi_migrator."""
    user, account = await _create_user_and_account(app_db_session)
    _, journal, lines = await _post_balanced_deposit(
        app_db_session, user, account, Decimal("250.0000")
    )
    journal_id = journal.id
    line_id = lines[0].id

    audit = AuditLog(
        actor_id=user.id,
        actor_role=UserRole.CUSTOMER.value,
        action="TEST_OWNER_TRIGGER",
        target_type="journal_entry",
        target_id=str(journal_id),
        result=AuditResult.SUCCESS.value,
        request_id=uuid4(),
    )
    app_db_session.add(audit)
    await app_db_session.commit()
    audit_id = audit.id

    for stmt in (
        update(JournalEntry).where(JournalEntry.id == journal_id).values(description="tampered"),
        delete(JournalEntry).where(JournalEntry.id == journal_id),
        update(LedgerEntry).where(LedgerEntry.id == line_id).values(amount=Decimal("1.0000")),
        delete(LedgerEntry).where(LedgerEntry.id == line_id),
        update(AuditLog).where(AuditLog.id == audit_id).values(action="TAMPERED"),
        delete(AuditLog).where(AuditLog.id == audit_id),
    ):
        with pytest.raises(DBAPIError, match="is immutable"):
            await migrator_db_session.execute(stmt)
        await migrator_db_session.rollback()


# -----------------------------------------------------------------------------
# FR-LED-001 / Invariant I-1: Deferred Double-Entry Balance Constraint Triggers
# -----------------------------------------------------------------------------
async def test_deferred_trigger_rejects_unbalanced_journal_on_commit(
    app_db_session: AsyncSession,
) -> None:
    user, account = await _create_user_and_account(app_db_session)
    gl_1000 = await _get_gl_account(app_db_session, "1000-THB")
    user_id = user.id
    account_id = account.id
    gl_1000_id = gl_1000.id
    await app_db_session.commit()

    txn = Transaction(
        type=TransactionType.DEPOSIT.value,
        status=TransactionStatus.COMPLETED.value,
        source_account_id=None,
        destination_account_id=account_id,
        amount=Decimal("500.0000"),
        currency_code=CurrencyCode.THB.value,
        category=TransactionCategory.OTHER.value,
        initiated_by_user_id=user_id,
    )
    app_db_session.add(txn)
    await app_db_session.flush()

    journal = JournalEntry(transaction_id=txn.id, description="Unbalanced test")
    app_db_session.add(journal)
    await app_db_session.flush()
    journal_id = journal.id

    # Deliberately unbalanced: DEBIT 500 vs CREDIT 400
    app_db_session.add_all(
        [
            LedgerEntry(
                journal_entry_id=journal_id,
                gl_account_id=gl_1000_id,
                side=LedgerSide.DEBIT.value,
                amount=Decimal("500.0000"),
                currency_code=CurrencyCode.THB.value,
            ),
            LedgerEntry(
                journal_entry_id=journal_id,
                account_id=account_id,
                side=LedgerSide.CREDIT.value,
                amount=Decimal("400.0000"),
                currency_code=CurrencyCode.THB.value,
            ),
        ]
    )
    await app_db_session.flush()

    with pytest.raises(IntegrityError, match="Unbalanced journal"):
        await app_db_session.commit()
    await app_db_session.rollback()

    # Verify rollback left zero journal rows persisted
    persisted = await app_db_session.execute(
        select(JournalEntry).where(JournalEntry.id == journal_id)
    )
    assert persisted.scalar_one_or_none() is None


async def test_deferred_trigger_rejects_empty_journal_on_commit(
    app_db_session: AsyncSession,
) -> None:
    user, account = await _create_user_and_account(app_db_session)
    user_id = user.id
    account_id = account.id
    await app_db_session.commit()

    txn = Transaction(
        type=TransactionType.DEPOSIT.value,
        status=TransactionStatus.COMPLETED.value,
        source_account_id=None,
        destination_account_id=account_id,
        amount=Decimal("100.0000"),
        currency_code=CurrencyCode.THB.value,
        category=TransactionCategory.OTHER.value,
        initiated_by_user_id=user_id,
    )
    app_db_session.add(txn)
    await app_db_session.flush()

    journal = JournalEntry(transaction_id=txn.id, description="Empty journal test")
    app_db_session.add(journal)
    await app_db_session.flush()

    with pytest.raises(IntegrityError, match="at least 2 balanced ledger lines"):
        await app_db_session.commit()
    await app_db_session.rollback()


# -----------------------------------------------------------------------------
# Core Schema CHECK, XOR & UNIQUE Constraints (SRS Section 9.2)
# -----------------------------------------------------------------------------
async def test_account_constraints_non_negative_balance_and_currency(
    app_db_session: AsyncSession,
) -> None:
    user, account = await _create_user_and_account(app_db_session)
    user_id = user.id
    account_id = account.id
    await app_db_session.commit()

    # Negative ledger_balance rejected
    with pytest.raises(IntegrityError):
        await app_db_session.execute(
            update(Account)
            .where(Account.id == account_id)
            .values(ledger_balance=Decimal("-0.0100"))
        )
    await app_db_session.rollback()

    # Unsupported currency rejected
    gl_2000 = await _get_gl_account(app_db_session, "2000-USD")
    bad_account = Account(
        user_id=user_id,
        parent_gl_account_id=gl_2000.id,
        account_number=f"99{uuid4().hex[:10]}",
        currency_code="EUR",
        status=AccountStatus.ACTIVE.value,
        ledger_balance=Decimal("0.0000"),
    )
    app_db_session.add(bad_account)
    with pytest.raises(IntegrityError):
        await app_db_session.flush()
    await app_db_session.rollback()


async def test_transaction_constraints_positive_amount_and_distinct_accounts(
    app_db_session: AsyncSession,
) -> None:
    user, account = await _create_user_and_account(app_db_session)
    user_id = user.id
    account_id = account.id
    await app_db_session.commit()

    # Zero amount rejected
    app_db_session.add(
        Transaction(
            type=TransactionType.DEPOSIT.value,
            status=TransactionStatus.PENDING.value,
            source_account_id=None,
            destination_account_id=account_id,
            amount=Decimal("0.0000"),
            currency_code=CurrencyCode.THB.value,
            category=TransactionCategory.OTHER.value,
            initiated_by_user_id=user_id,
        )
    )
    with pytest.raises(IntegrityError):
        await app_db_session.flush()
    await app_db_session.rollback()

    # Same source and destination rejected
    app_db_session.add(
        Transaction(
            type=TransactionType.TRANSFER.value,
            status=TransactionStatus.PENDING.value,
            source_account_id=account_id,
            destination_account_id=account_id,
            amount=Decimal("50.0000"),
            currency_code=CurrencyCode.THB.value,
            category=TransactionCategory.TRANSFER.value,
            initiated_by_user_id=user_id,
        )
    )
    with pytest.raises(IntegrityError):
        await app_db_session.flush()
    await app_db_session.rollback()


async def test_ledger_entry_xor_constraint(app_db_session: AsyncSession) -> None:
    user, account = await _create_user_and_account(app_db_session)
    gl_1000 = await _get_gl_account(app_db_session, "1000-THB")
    _, journal, _ = await _post_balanced_deposit(app_db_session, user, account, Decimal("100.0000"))
    journal_id = journal.id
    account_id = account.id
    gl_1000_id = gl_1000.id

    # Both account_id and gl_account_id set -> XOR violation
    app_db_session.add(
        LedgerEntry(
            journal_entry_id=journal_id,
            account_id=account_id,
            gl_account_id=gl_1000_id,
            side=LedgerSide.DEBIT.value,
            amount=Decimal("10.0000"),
            currency_code=CurrencyCode.THB.value,
        )
    )
    with pytest.raises(IntegrityError):
        await app_db_session.flush()
    await app_db_session.rollback()

    # Both NULL -> XOR violation
    app_db_session.add(
        LedgerEntry(
            journal_entry_id=journal_id,
            account_id=None,
            gl_account_id=None,
            side=LedgerSide.DEBIT.value,
            amount=Decimal("10.0000"),
            currency_code=CurrencyCode.THB.value,
        )
    )
    with pytest.raises(IntegrityError):
        await app_db_session.flush()
    await app_db_session.rollback()


async def test_idempotency_key_unique_per_user(app_db_session: AsyncSession) -> None:
    user, _ = await _create_user_and_account(app_db_session)
    user_id = user.id
    await app_db_session.commit()

    shared_key: UUID = uuid4()
    expires = datetime.now(UTC) + timedelta(hours=72)
    app_db_session.add(
        IdempotencyKey(
            user_id=user_id,
            idempotency_key=shared_key,
            request_hash="a" * 64,
            status=IdempotencyStatus.IN_FLIGHT.value,
            expires_at=expires,
        )
    )
    await app_db_session.commit()

    app_db_session.add(
        IdempotencyKey(
            user_id=user_id,
            idempotency_key=shared_key,
            request_hash="a" * 64,
            status=IdempotencyStatus.IN_FLIGHT.value,
            expires_at=expires,
        )
    )
    with pytest.raises(IntegrityError):
        await app_db_session.flush()
    await app_db_session.rollback()


async def test_deleting_ai_conversation_cascades_messages_but_preserves_tool_calls(
    app_db_session: AsyncSession,
) -> None:
    user, _ = await _create_user_and_account(app_db_session)
    user_id = user.id
    conv = AIConversation(
        user_id=user_id,
        title="Spending Q&A",
        language=LanguageCode.TH.value,
        expires_at=datetime.now(UTC) + timedelta(days=90),
    )
    app_db_session.add(conv)
    await app_db_session.flush()
    conv_id = conv.id

    msg = AIMessage(
        conversation_id=conv_id,
        role=AIMessageRole.USER.value,
        content="เดือนนี้ใช้ไปเท่าไหร่",
    )
    app_db_session.add(msg)
    await app_db_session.flush()
    msg_id = msg.id

    tool_call = AIToolCall(
        conversation_id=conv_id,
        message_id=msg_id,
        user_id=user_id,
        tool_name="get_spending_by_category",
        argument_hash="b" * 64,
        result_size=5,
        latency_ms=42,
        outcome=AIToolOutcome.SUCCESS.value,
    )
    app_db_session.add(tool_call)
    await app_db_session.commit()
    tool_call_id = tool_call.id

    # Delete conversation via SQL and clear identity map so DB CASCADE / SET NULL are observed
    await app_db_session.execute(
        text("DELETE FROM ai_conversations WHERE id = :cid"), {"cid": conv_id}
    )
    await app_db_session.commit()
    app_db_session.expire_all()

    # Message deleted via CASCADE
    msg_check = await app_db_session.execute(select(AIMessage).where(AIMessage.id == msg_id))
    assert msg_check.scalar_one_or_none() is None

    # Security telemetry preserved with SET NULL
    tc_check = await app_db_session.execute(select(AIToolCall).where(AIToolCall.id == tool_call_id))
    preserved = tc_check.scalar_one()
    assert preserved.conversation_id is None
    assert preserved.message_id is None
    assert preserved.user_id == user_id


async def test_joddi_app_privilege_hardening_enforced(app_db_session: AsyncSession) -> None:
    """Migration 0008: joddi_app cannot mutate gl_accounts, alembic_version, or delete core rows."""
    for stmt in (
        "UPDATE gl_accounts SET name = 'Tampered' WHERE code = '1000-THB'",
        "DELETE FROM gl_accounts WHERE code = '1000-THB'",
        "UPDATE alembic_version SET version_num = '0001_bad'",
        "DELETE FROM transactions",
        "DELETE FROM accounts",
        "DELETE FROM reconciliation_runs",
    ):
        with pytest.raises((DBAPIError, ProgrammingError)):
            await app_db_session.execute(text(stmt))
        await app_db_session.rollback()
