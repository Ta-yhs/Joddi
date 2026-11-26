"""Financial Integrity Tests FIT-1 through FIT-5 against live PostgreSQL (SRS Section 10.1)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from finora.core.enums import (
    CurrencyCode,
    TransactionCategory,
    UserRole,
    UserStatus,
)
from finora.core.errors import AppError, ErrorCode
from finora.modules.accounts.models import Account
from finora.modules.accounts.service import AccountService
from finora.modules.identity.models import User
from finora.modules.ledger.models import JournalEntry, LedgerEntry
from finora.modules.ledger.service import LedgerPostingService
from finora.modules.transactions.idempotency import compute_request_hash
from finora.modules.transactions.models import Transaction
from finora.modules.transactions.schemas import DepositRequest, TransferRequest, WithdrawalRequest
from finora.modules.transactions.service import MoneyMovementResult, TransactionService


async def _seed_user_and_account(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    currency: CurrencyCode = CurrencyCode.THB,
    initial_deposit: Decimal | None = None,
) -> tuple[User, Account]:
    async with session_factory() as session:
        user = User(
            email=f"fit-{uuid4().hex[:10]}@example.com",
            password_hash="$argon2id$v=19$m=65536,t=3,p=4$dummyhash",
            display_name="FIT User",
            role=UserRole.CUSTOMER.value,
            status=UserStatus.ACTIVE.value,
        )
        session.add(user)
        await session.commit()

        account = await AccountService.create_account(
            session,
            user=user,
            currency_code=currency,
            request_id=uuid4(),
            source_ip="127.0.0.1",
        )

    if initial_deposit is not None and initial_deposit > 0:
        amount_str = (
            f"{initial_deposit:.0f}" if currency == CurrencyCode.LAK else f"{initial_deposit:.2f}"
        )
        req = DepositRequest(
            destination_account_id=account.id,
            amount=amount_str,
            currency_code=currency,
            category=TransactionCategory.SALARY,
        )
        await TransactionService.execute_deposit(
            session_factory,
            user=user,
            data=req,
            idempotency_key=uuid4(),
            request_hash=compute_request_hash("POST", "/deposits", req.model_dump(mode="json")),
            request_id=uuid4(),
            source_ip="127.0.0.1",
        )
    return user, account


# -----------------------------------------------------------------------------
# FIT-1: Property-Based Randomized Sequence Verifying Invariants I-1 to I-3
# -----------------------------------------------------------------------------
_OP_STRATEGY = st.lists(
    st.tuples(
        st.sampled_from(["DEPOSIT", "WITHDRAWAL", "TRANSFER"]),
        st.sampled_from([0, 1]),
        st.integers(min_value=1, max_value=500),
    ),
    min_size=5,
    max_size=15,
)


@settings(
    max_examples=8,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(operations=_OP_STRATEGY)
async def test_fit1_property_based_ledger_invariants(
    test_session_factory: async_sessionmaker[AsyncSession],
    operations: list[tuple[str, int, int]],
) -> None:
    """FIT-1: Randomized deposits/withdrawals/transfers preserve I-1, I-2, I-3 after every step."""
    user_a, acc_a = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.USD, initial_deposit=Decimal("200.00")
    )
    user_b, acc_b = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.USD, initial_deposit=Decimal("200.00")
    )
    actors = [(user_a, acc_a, acc_b), (user_b, acc_b, acc_a)]

    for op_kind, actor_idx, cents_units in operations:
        actor_user, src_acc, dst_acc = actors[actor_idx]
        amount_str = f"{Decimal(cents_units) / Decimal('10'):.2f}"
        try:
            if op_kind == "DEPOSIT":
                dep = DepositRequest(
                    destination_account_id=src_acc.id,
                    amount=amount_str,
                    currency_code=CurrencyCode.USD,
                    category=TransactionCategory.OTHER,
                )
                await TransactionService.execute_deposit(
                    test_session_factory,
                    user=actor_user,
                    data=dep,
                    idempotency_key=uuid4(),
                    request_hash=compute_request_hash("POST", "/dep", dep.model_dump(mode="json")),
                    request_id=uuid4(),
                    source_ip="127.0.0.1",
                )
            elif op_kind == "WITHDRAWAL":
                wd = WithdrawalRequest(
                    source_account_id=src_acc.id,
                    amount=amount_str,
                    currency_code=CurrencyCode.USD,
                    category=TransactionCategory.FOOD,
                )
                await TransactionService.execute_withdrawal(
                    test_session_factory,
                    user=actor_user,
                    data=wd,
                    idempotency_key=uuid4(),
                    request_hash=compute_request_hash("POST", "/wd", wd.model_dump(mode="json")),
                    request_id=uuid4(),
                    source_ip="127.0.0.1",
                )
            else:
                tr = TransferRequest(
                    source_account_id=src_acc.id,
                    destination_account_number=dst_acc.account_number,
                    amount=amount_str,
                    currency_code=CurrencyCode.USD,
                    category=TransactionCategory.TRANSFER,
                )
                await TransactionService.execute_transfer(
                    test_session_factory,
                    user=actor_user,
                    data=tr,
                    idempotency_key=uuid4(),
                    request_hash=compute_request_hash("POST", "/tr", tr.model_dump(mode="json")),
                    request_id=uuid4(),
                    source_ip="127.0.0.1",
                )
        except AppError as exc:
            # Expected rejections (e.g., INSUFFICIENT_FUNDS) are valid in random sequences
            assert exc.code in {ErrorCode.INSUFFICIENT_FUNDS, ErrorCode.LIMIT_EXCEEDED}

        async with test_session_factory() as check_session:
            report = await LedgerPostingService.verify_ledger_invariants(check_session)
            assert report.passed, f"Invariant failure after {op_kind}: {report.discrepancies}"


# -----------------------------------------------------------------------------
# FIT-2: 100 Concurrent Transfers From One Funded Account — Zero Overdraft
# -----------------------------------------------------------------------------
async def test_fit2_hundred_concurrent_transfers_never_overdraw(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """FIT-2: 100 concurrent 25.00 THB transfers from 1000.00 THB -> 40 succeed, 60 fail."""
    user_a, acc_a = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.THB, initial_deposit=Decimal("1000.00")
    )
    _, acc_b = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.THB, initial_deposit=Decimal("0.00")
    )

    async def _attempt_transfer() -> str:
        req = TransferRequest(
            source_account_id=acc_a.id,
            destination_account_number=acc_b.account_number,
            amount="25.00",
            currency_code=CurrencyCode.THB,
            category=TransactionCategory.TRANSFER,
        )
        try:
            await TransactionService.execute_transfer(
                test_session_factory,
                user=user_a,
                data=req,
                idempotency_key=uuid4(),
                request_hash=compute_request_hash("POST", "/tr", req.model_dump(mode="json")),
                request_id=uuid4(),
                source_ip="127.0.0.1",
            )
            return "SUCCESS"
        except AppError as exc:
            assert exc.code == ErrorCode.INSUFFICIENT_FUNDS
            return "INSUFFICIENT_FUNDS"

    outcomes = await asyncio.gather(*[_attempt_transfer() for _ in range(100)])
    assert outcomes.count("SUCCESS") == 40
    assert outcomes.count("INSUFFICIENT_FUNDS") == 60

    async with test_session_factory() as session:
        bal_a = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_a.id))
        ).scalar_one()
        bal_b = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_b.id))
        ).scalar_one()
        assert bal_a == Decimal("0.0000")
        assert bal_b == Decimal("1000.0000")

        report = await LedgerPostingService.verify_ledger_invariants(session)
        assert report.passed, report.discrepancies


# -----------------------------------------------------------------------------
# FIT-3: Opposing Concurrent Transfers (A -> B and B -> A) — Zero Deadlocks
# -----------------------------------------------------------------------------
async def test_fit3_opposing_concurrent_transfers_never_deadlock(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """FIT-3: 30 A->B and 30 B->A concurrent transfers complete with 0 deadlocks & exact value."""
    user_a, acc_a = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.THB, initial_deposit=Decimal("10000.00")
    )
    user_b, acc_b = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.THB, initial_deposit=Decimal("10000.00")
    )

    async def _send(sender: User, src_id: UUID, dst_num: str) -> MoneyMovementResult:
        req = TransferRequest(
            source_account_id=src_id,
            destination_account_number=dst_num,
            amount="100.00",
            currency_code=CurrencyCode.THB,
            category=TransactionCategory.TRANSFER,
        )
        return await TransactionService.execute_transfer(
            test_session_factory,
            user=sender,
            data=req,
            idempotency_key=uuid4(),
            request_hash=compute_request_hash("POST", "/tr", req.model_dump(mode="json")),
            request_id=uuid4(),
            source_ip="127.0.0.1",
        )

    tasks = []
    for _ in range(30):
        tasks.append(_send(user_a, acc_a.id, acc_b.account_number))
        tasks.append(_send(user_b, acc_b.id, acc_a.account_number))

    results = await asyncio.gather(*tasks)
    assert len(results) == 60
    assert all(r.status_code == 201 for r in results)

    async with test_session_factory() as session:
        bal_a = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_a.id))
        ).scalar_one()
        bal_b = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_b.id))
        ).scalar_one()
        assert bal_a == Decimal("10000.0000")
        assert bal_b == Decimal("10000.0000")
        assert bal_a + bal_b == Decimal("20000.0000")

        report = await LedgerPostingService.verify_ledger_invariants(session)
        assert report.passed, report.discrepancies


# -----------------------------------------------------------------------------
# FIT-4: Concurrent Duplicate Idempotency-Key & Payload Mismatch (422)
# -----------------------------------------------------------------------------
async def test_fit4_concurrent_idempotency_creates_single_txn_and_rejects_mismatch(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """FIT-4: 10 concurrent identical-key requests -> 1 txn; replay -> 201; diff payload -> 422."""
    user_a, acc_a = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.USD, initial_deposit=Decimal("500.00")
    )
    _, acc_b = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.USD, initial_deposit=Decimal("0.00")
    )

    shared_key = uuid4()
    req = TransferRequest(
        source_account_id=acc_a.id,
        destination_account_number=acc_b.account_number,
        amount="75.00",
        currency_code=CurrencyCode.USD,
        category=TransactionCategory.TRANSFER,
        memo="Idempotent test",
    )
    req_hash = compute_request_hash("POST", "/api/v1/transactions/transfers", req.model_dump())

    async def _fire() -> tuple[str, str | None]:
        try:
            res = await TransactionService.execute_transfer(
                test_session_factory,
                user=user_a,
                data=req,
                idempotency_key=shared_key,
                request_hash=req_hash,
                request_id=uuid4(),
                source_ip="127.0.0.1",
            )
            return ("REPLAYED" if res.replayed else "CREATED"), str(res.body["id"])
        except AppError as exc:
            assert exc.code == ErrorCode.IDEMPOTENCY_IN_FLIGHT
            assert exc.status_code == 409
            return "IN_FLIGHT", None

    outcomes = await asyncio.gather(*[_fire() for _ in range(10)])
    created = [o for o in outcomes if o[0] == "CREATED"]
    assert len(created) == 1
    original_txn_id = created[0][1]

    # Sequential retry with same key + same payload replays identical transaction_id
    replayed = await TransactionService.execute_transfer(
        test_session_factory,
        user=user_a,
        data=req,
        idempotency_key=shared_key,
        request_hash=req_hash,
        request_id=uuid4(),
        source_ip="127.0.0.1",
    )
    assert replayed.replayed is True
    assert replayed.status_code == 201
    assert str(replayed.body["id"]) == original_txn_id

    # Verify exactly ONE transfer happened on the balance
    async with test_session_factory() as session:
        bal_a = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_a.id))
        ).scalar_one()
        bal_b = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_b.id))
        ).scalar_one()
        assert bal_a == Decimal("425.0000")
        assert bal_b == Decimal("75.0000")

    # Same key with modified payload -> 422 IDEMPOTENCY_PAYLOAD_MISMATCH
    modified_req = TransferRequest(
        source_account_id=acc_a.id,
        destination_account_number=acc_b.account_number,
        amount="99.00",
        currency_code=CurrencyCode.USD,
        category=TransactionCategory.TRANSFER,
        memo="Tampered",
    )
    modified_hash = compute_request_hash(
        "POST", "/api/v1/transactions/transfers", modified_req.model_dump()
    )
    with pytest.raises(AppError) as exc_info:
        await TransactionService.execute_transfer(
            test_session_factory,
            user=user_a,
            data=modified_req,
            idempotency_key=shared_key,
            request_hash=modified_hash,
            request_id=uuid4(),
            source_ip="127.0.0.1",
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == ErrorCode.IDEMPOTENCY_PAYLOAD_MISMATCH


# -----------------------------------------------------------------------------
# FIT-5: Fault Injection Mid-Posting — Complete Atomic Rollback
# -----------------------------------------------------------------------------
async def test_fit5_mid_posting_fault_rolls_back_completely(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """FIT-5: Crash between debit and credit writes leaves 0 journal/ledger/balance mutations."""
    user_a, acc_a = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.USD, initial_deposit=Decimal("300.00")
    )
    _, acc_b = await _seed_user_and_account(
        test_session_factory, currency=CurrencyCode.USD, initial_deposit=Decimal("100.00")
    )

    async with test_session_factory() as session:
        journals_before = (await session.execute(select(func.count(JournalEntry.id)))).scalar_one()
        lines_before = (await session.execute(select(func.count(LedgerEntry.id)))).scalar_one()
        txns_before = (
            await session.execute(
                select(func.count(Transaction.id)).where(Transaction.source_account_id == acc_a.id)
            )
        ).scalar_one()

    async def _faulty_persist(session: AsyncSession, entries: Sequence[LedgerEntry]) -> None:
        # Flush the first (DEBIT) line, then crash before the CREDIT line is persisted
        session.add(entries[0])
        await session.flush()
        raise RuntimeError("Simulated mid-posting crash between DEBIT and CREDIT writes")

    req = TransferRequest(
        source_account_id=acc_a.id,
        destination_account_number=acc_b.account_number,
        amount="120.00",
        currency_code=CurrencyCode.USD,
        category=TransactionCategory.TRANSFER,
    )
    with (
        patch.object(LedgerPostingService, "_persist_ledger_lines", side_effect=_faulty_persist),
        pytest.raises(RuntimeError, match="Simulated mid-posting crash"),
    ):
        await TransactionService.execute_transfer(
            test_session_factory,
            user=user_a,
            data=req,
            idempotency_key=uuid4(),
            request_hash=compute_request_hash("POST", "/tr", req.model_dump(mode="json")),
            request_id=uuid4(),
            source_ip="127.0.0.1",
        )

    async with test_session_factory() as session:
        bal_a = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_a.id))
        ).scalar_one()
        bal_b = (
            await session.execute(select(Account.ledger_balance).where(Account.id == acc_b.id))
        ).scalar_one()
        journals_after = (await session.execute(select(func.count(JournalEntry.id)))).scalar_one()
        lines_after = (await session.execute(select(func.count(LedgerEntry.id)))).scalar_one()
        txns_after = (
            await session.execute(
                select(func.count(Transaction.id)).where(Transaction.source_account_id == acc_a.id)
            )
        ).scalar_one()

        assert bal_a == Decimal("300.0000")
        assert bal_b == Decimal("100.0000")
        assert journals_after == journals_before
        assert lines_after == lines_before
        assert txns_after == txns_before

        report = await LedgerPostingService.verify_ledger_invariants(session)
        assert report.passed, report.discrepancies
