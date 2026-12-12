"""Integration & ledger invariant tests for cross-currency FX transfers and exchange rates."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.enums import UserRole
from joddi.main import create_app
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER
from joddi.modules.identity.models import User
from joddi.modules.ledger.models import JournalEntry, LedgerEntry
from joddi.modules.ledger.service import LedgerPostingService


@asynccontextmanager
async def _make_client(
    test_session_factory: async_sessionmaker[AsyncSession],
    *,
    role: UserRole = UserRole.CUSTOMER,
) -> AsyncIterator[tuple[AsyncClient, str, str]]:
    async def _override_db() -> AsyncSession:  # type: ignore[misc]
        async with test_session_factory() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_db_session_factory] = lambda: test_session_factory

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        email = f"fx-{role.value.lower()}-{uuid4().hex[:10]}@example.com"
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": "FX User",
                "preferred_language": "en",
                "timezone": "Asia/Vientiane",
            },
        )
        assert reg.status_code == 201
        user_id: str = reg.json()["user"]["id"]
        if role == UserRole.ADMIN:
            async with test_session_factory() as session:
                await session.execute(
                    update(User).where(User.id == UUID(user_id)).values(role=UserRole.ADMIN.value)
                )
                await session.commit()

        login = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "StrongPassword!2026"},
        )
        assert login.status_code == 200
        csrf = client.cookies.get(CSRF_COOKIE)
        assert csrf is not None
        yield client, user_id, csrf


async def test_cross_currency_transfers_four_line_gl_and_reversal_invariants(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust_a, _, csrf_a),
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust_b, _, csrf_b),
        _make_client(test_session_factory, role=UserRole.ADMIN) as (admin_client, _, csrf_adm),
    ):
        # Verify all 6 directed rates seeded
        rates_resp = await cust_a.get("/api/v1/fx/rates")
        assert rates_resp.status_code == 200
        pairs = {(r["base_currency"], r["quote_currency"]) for r in rates_resp.json()["rates"]}
        assert pairs == {
            ("USD", "LAK"),
            ("LAK", "USD"),
            ("USD", "THB"),
            ("THB", "USD"),
            ("THB", "LAK"),
            ("LAK", "THB"),
        }

        acc_usd = (
            await cust_a.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_a}
            )
        ).json()
        acc_lak = (
            await cust_b.post(
                "/api/v1/accounts", json={"currency_code": "LAK"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()
        acc_thb = (
            await cust_b.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()

        # Deposit 500.00 USD into source account
        dep = await cust_a.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc_usd["id"],
                "amount": "500.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": str(uuid4())},
        )
        assert dep.status_code == 201

        # Preview quote USD -> LAK for 100.00 USD
        quote = await cust_a.get(
            "/api/v1/fx/quote",
            params={"from_currency": "USD", "to_currency": "LAK", "amount": "100.00"},
        )
        assert quote.status_code == 200
        q_body = quote.json()
        assert Decimal(q_body["destination_amount"]) > 0

        # Slippage check rejects stale expected_rate
        slippage = await cust_a.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_usd["id"],
                "destination_account_number": acc_lak["account_number"],
                "amount": "100.00",
                "currency_code": "USD",
                "category": "TRANSFER",
                "expected_rate": "1000.00",
            },
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": str(uuid4())},
        )
        assert slippage.status_code == 409
        assert slippage.json()["error"]["code"] == "FX_RATE_SLIPPAGE"

        # Execute USD -> LAK FX transfer
        fx_transfer = await cust_a.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_usd["id"],
                "destination_account_number": acc_lak["account_number"],
                "amount": "100.00",
                "currency_code": "USD",
                "category": "TRANSFER",
                "memo": "Cross currency USD to LAK",
                "expected_rate": q_body["effective_rate"],
            },
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": str(uuid4())},
        )
        assert fx_transfer.status_code == 201
        fx_body = fx_transfer.json()
        assert fx_body["amount"] == "100.00"
        assert fx_body["currency_code"] == "USD"
        assert fx_body["destination_amount"] == q_body["destination_amount"]
        assert fx_body["destination_currency_code"] == "LAK"

        # Verify 4 balanced ledger lines in PostgreSQL (2 in USD, 2 in LAK)
        journal = (
            await app_db_session.execute(
                select(JournalEntry).where(JournalEntry.transaction_id == UUID(fx_body["id"]))
            )
        ).scalar_one()
        lines = list(
            (
                await app_db_session.execute(
                    select(LedgerEntry).where(LedgerEntry.journal_entry_id == journal.id)
                )
            )
            .scalars()
            .all()
        )
        assert len(lines) == 4
        usd_lines = [line for line in lines if line.currency_code == "USD"]
        lak_lines = [line for line in lines if line.currency_code == "LAK"]
        assert len(usd_lines) == 2
        assert len(lak_lines) == 2
        assert sum(line.amount for line in usd_lines if line.side == "DEBIT") == Decimal("100.0000")
        assert sum(line.amount for line in usd_lines if line.side == "CREDIT") == Decimal(
            "100.0000"
        )
        assert sum(line.amount for line in lak_lines if line.side == "DEBIT") == Decimal(
            q_body["destination_amount"]
        )
        assert sum(line.amount for line in lak_lines if line.side == "CREDIT") == Decimal(
            q_body["destination_amount"]
        )

        # Execute USD -> THB FX transfer as well
        thb_quote = (
            await cust_a.get(
                "/api/v1/fx/quote",
                params={"from_currency": "USD", "to_currency": "THB", "amount": "50.00"},
            )
        ).json()
        fx_thb = await cust_a.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_usd["id"],
                "destination_account_number": acc_thb["account_number"],
                "amount": "50.00",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": str(uuid4())},
        )
        assert fx_thb.status_code == 201
        assert fx_thb.json()["destination_amount"] == thb_quote["destination_amount"]

        # Verify ledger invariants I-1, I-2, I-3 across all currencies
        report = await LedgerPostingService.verify_ledger_invariants(app_db_session)
        assert report.passed, report.discrepancies

        # Admin compensating reversal of the FX USD->LAK transfer mirrors all 4 lines cleanly
        rev = await admin_client.post(
            f"/api/v1/admin/transactions/{fx_body['id']}/reverse",
            json={"reason": "FX reversal audit test"},
            headers={CSRF_HEADER: csrf_adm, "Idempotency-Key": str(uuid4())},
        )
        assert rev.status_code == 201
        rev_txn = rev.json()["reversal_transaction"]
        assert rev_txn["currency_code"] == "LAK"
        assert rev_txn["destination_currency_code"] == "USD"

        report_after_rev = await LedgerPostingService.verify_ledger_invariants(app_db_session)
        assert report_after_rev.passed, report_after_rev.discrepancies


async def test_admin_rate_update_with_spread_and_tiny_amount_rejection(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust, _, csrf_c),
        _make_client(test_session_factory, role=UserRole.ADMIN) as (admin_client, _, csrf_a),
    ):
        # Customer cannot update FX rates
        forbidden = await cust.put(
            "/api/v1/admin/exchange-rates",
            json={
                "base_currency": "USD",
                "quote_currency": "THB",
                "rate": "35.00",
                "spread_bps": 50,
            },
            headers={CSRF_HEADER: csrf_c},
        )
        assert forbidden.status_code == 403

        # Admin updates USD->THB rate with 100 bps (1%) spread
        updated = await admin_client.put(
            "/api/v1/admin/exchange-rates",
            json={
                "base_currency": "USD",
                "quote_currency": "THB",
                "rate": "35.00000000",
                "spread_bps": 100,
            },
            headers={CSRF_HEADER: csrf_a},
        )
        assert updated.status_code == 200
        assert updated.json()["spread_bps"] == 100

        q = await cust.get(
            "/api/v1/fx/quote",
            params={"from_currency": "USD", "to_currency": "THB", "amount": "100.00"},
        )
        assert q.status_code == 200
        assert q.json()["effective_rate"] == "34.65"
        assert q.json()["destination_amount"] == "3465.00"

        # Tiny LAK -> USD conversion that rounds to 0.00 USD is rejected cleanly
        tiny = await cust.get(
            "/api/v1/fx/quote",
            params={"from_currency": "LAK", "to_currency": "USD", "amount": "1"},
        )
        assert tiny.status_code == 422

        # Restore default rate so subsequent tests stay deterministic
        await admin_client.put(
            "/api/v1/admin/exchange-rates",
            json={
                "base_currency": "USD",
                "quote_currency": "THB",
                "rate": "34.50000000",
                "spread_bps": 0,
            },
            headers={CSRF_HEADER: csrf_a},
        )
