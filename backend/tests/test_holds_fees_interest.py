"""Integration, concurrency, and ledger invariant tests for holds, fees, and interest."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.enums import UserRole
from joddi.main import create_app
from joddi.modules.holds_fees.models import AccountHold
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER
from joddi.modules.identity.models import User
from joddi.modules.ledger.models import GLAccount, LedgerEntry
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
        email = f"hfi-{role.value.lower()}-{uuid4().hex[:10]}@example.com"
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": "HFI User",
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


async def test_account_holds_available_balance_capture_release_and_concurrency(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust, _, csrf_c),
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (other, _, csrf_o),
        _make_client(test_session_factory, role=UserRole.ADMIN) as (admin, _, csrf_a),
    ):
        acc = (
            await cust.post(
                "/api/v1/accounts",
                headers={CSRF_HEADER: csrf_c},
                json={"currency_code": "USD"},
            )
        ).json()
        acc_id = acc["id"]
        other_acc = (
            await other.post(
                "/api/v1/accounts",
                headers={CSRF_HEADER: csrf_o},
                json={"currency_code": "USD"},
            )
        ).json()

        dep = await cust.post(
            "/api/v1/transactions/deposits",
            headers={CSRF_HEADER: csrf_c, "Idempotency-Key": str(uuid4())},
            json={
                "destination_account_id": acc_id,
                "amount": "500.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
        )
        assert dep.status_code == 201

        # Admin places temporary hold of 200.00 USD
        hold1_resp = await admin.post(
            f"/api/v1/admin/accounts/{acc_id}/holds",
            headers={CSRF_HEADER: csrf_a},
            json={
                "amount": "200.00",
                "reason": "Hotel pre-authorization",
                "expires_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat(),
            },
        )
        assert hold1_resp.status_code == 201
        hold1 = hold1_resp.json()

        # Verify customer sees ledger=500.00, held=200.00, available=300.00
        detail = (await cust.get(f"/api/v1/accounts/{acc_id}")).json()
        assert detail["ledger_balance"] == "500.00"
        assert detail["held_balance"] == "200.00"
        assert detail["available_balance"] == "300.00"

        holds_list = (await cust.get(f"/api/v1/accounts/{acc_id}/holds")).json()
        assert holds_list["held_balance"] == "200.00"
        assert len(holds_list["items"]) == 1

        # Non-owner cannot list holds
        assert (await other.get(f"/api/v1/accounts/{acc_id}/holds")).status_code == 404

        # Withdrawing 350.00 exceeds available 300.00 -> rejected
        over_wd = await cust.post(
            "/api/v1/transactions/withdrawals",
            headers={CSRF_HEADER: csrf_c, "Idempotency-Key": str(uuid4())},
            json={
                "source_account_id": acc_id,
                "amount": "240.00",
                "currency_code": "USD",
                "category": "OTHER",
            },
        )
        assert over_wd.status_code == 201

        # Now available_balance is 60.00 (ledger=260.00, held=200.00). Try withdrawing 100.00 -> 422
        blocked_wd = await cust.post(
            "/api/v1/transactions/withdrawals",
            headers={CSRF_HEADER: csrf_c, "Idempotency-Key": str(uuid4())},
            json={
                "source_account_id": acc_id,
                "amount": "100.00",
                "currency_code": "USD",
                "category": "OTHER",
            },
        )
        assert blocked_wd.status_code == 422
        assert blocked_wd.json()["error"]["code"] == "INSUFFICIENT_FUNDS"

        # Race: customer transfers 50.00 USD while admin tries to place a 50.00 USD hold on 60.00
        res_transfer, res_hold = await asyncio.gather(
            cust.post(
                "/api/v1/transactions/transfers",
                headers={CSRF_HEADER: csrf_c, "Idempotency-Key": str(uuid4())},
                json={
                    "source_account_id": acc_id,
                    "destination_account_number": other_acc["account_number"],
                    "amount": "50.00",
                    "currency_code": "USD",
                    "category": "TRANSFER",
                },
            ),
            admin.post(
                f"/api/v1/admin/accounts/{acc_id}/holds",
                headers={CSRF_HEADER: csrf_a},
                json={"amount": "50.00", "reason": "Concurrent security hold"},
            ),
        )
        statuses = sorted([res_transfer.status_code, res_hold.status_code])
        assert statuses == [201, 422]

        # Admin releases hold1 -> available_balance frees 200.00 USD
        rel = await admin.post(
            f"/api/v1/admin/holds/{hold1['id']}/release",
            headers={CSRF_HEADER: csrf_a},
            json={"reason": "Checkout completed without charge"},
        )
        assert rel.status_code == 200
        assert rel.json()["status"] == "RELEASED"

        # Double-release returns 409 HOLD_INVALID_STATE
        rel_again = await admin.post(
            f"/api/v1/admin/holds/{hold1['id']}/release",
            headers={CSRF_HEADER: csrf_a},
            json={"reason": "Duplicate release"},
        )
        assert rel_again.status_code == 409
        assert rel_again.json()["error"]["code"] == "HOLD_INVALID_STATE"

        # Place new 40.00 hold and CAPTURE it -> posts balanced WITHDRAWAL & clears hold
        hold2 = (
            await admin.post(
                f"/api/v1/admin/accounts/{acc_id}/holds",
                headers={CSRF_HEADER: csrf_a},
                json={"amount": "40.00", "reason": "Final settlement"},
            )
        ).json()
        cap = await admin.post(
            f"/api/v1/admin/holds/{hold2['id']}/capture",
            headers={CSRF_HEADER: csrf_a},
            json={"reason": "Merchant settlement"},
        )
        assert cap.status_code == 200
        cap_json = cap.json()
        assert cap_json["status"] == "CAPTURED"
        assert cap_json["captured_transaction_id"] is not None

        # Cannot capture again
        assert (
            await admin.post(
                f"/api/v1/admin/holds/{hold2['id']}/capture",
                headers={CSRF_HEADER: csrf_a},
                json={"reason": "Retry capture"},
            )
        ).status_code == 409

        report = await LedgerPostingService.verify_ledger_invariants(app_db_session)
        assert report.passed is True


async def test_fees_interest_accrual_idempotency_and_gl_invariants(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust, _, csrf_c),
        _make_client(test_session_factory, role=UserRole.ADMIN) as (admin, _, csrf_a),
    ):
        acc = (
            await cust.post(
                "/api/v1/accounts",
                headers={CSRF_HEADER: csrf_c},
                json={"currency_code": "THB"},
            )
        ).json()
        acc_id = acc["id"]
        assert acc["annual_interest_rate_bps"] == 150

        await cust.post(
            "/api/v1/transactions/deposits",
            headers={CSRF_HEADER: csrf_c, "Idempotency-Key": str(uuid4())},
            json={
                "destination_account_id": acc_id,
                "amount": "10015.00",
                "currency_code": "THB",
                "category": "SALARY",
            },
        )

        # Admin charges 15.00 THB maintenance fee -> balance becomes 10000.00 THB
        fee_resp = await admin.post(
            f"/api/v1/admin/accounts/{acc_id}/fees",
            headers={CSRF_HEADER: csrf_a},
            json={"amount": "15.00", "description": "Monthly maintenance fee"},
        )
        assert fee_resp.status_code == 201
        fee_txn = fee_resp.json()
        assert fee_txn["type"] == "FEE"
        assert fee_txn["amount"] == "15.00"

        # Verify GL 4000-THB was credited 15.00
        gl_4000 = (
            await app_db_session.execute(select(GLAccount).where(GLAccount.code == "4000-THB"))
        ).scalar_one()
        fee_credit = (
            (
                await app_db_session.execute(
                    select(LedgerEntry.amount).where(
                        LedgerEntry.gl_account_id == gl_4000.id,
                        LedgerEntry.side == "CREDIT",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert Decimal("15.0000") in fee_credit

        # Verify admin account listing works cleanly
        adm_accs = await admin.get(
            "/api/v1/admin/accounts", params={"account_number": acc["account_number"]}
        )
        assert adm_accs.status_code == 200
        assert adm_accs.json()["accounts"][0]["ledger_balance"] == "10000.00"

        # Run interest for unique historical period
        p_start = "2020-01-01"
        p_end = "2020-01-31"
        expected_interest = (
            Decimal("10000.00") * Decimal("0.015") * Decimal("31") / Decimal("365")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)

        int_run_1 = await admin.post(
            "/api/v1/admin/interest/run",
            headers={CSRF_HEADER: csrf_a},
            json={"period_start": p_start, "period_end": p_end},
        )
        assert int_run_1.status_code == 200
        matching = [a for a in int_run_1.json()["accruals"] if a["account_id"] == acc_id]
        assert len(matching) == 1
        assert Decimal(matching[0]["interest_amount"]) == expected_interest

        # Re-running the same period is idempotent (no duplicate credit for acc_id)
        int_run_2 = await admin.post(
            "/api/v1/admin/interest/run",
            headers={CSRF_HEADER: csrf_a},
            json={"period_start": p_start, "period_end": p_end},
        )
        assert int_run_2.status_code == 200
        assert not [a for a in int_run_2.json()["accruals"] if a["account_id"] == acc_id]

        detail_after = (await cust.get(f"/api/v1/accounts/{acc_id}")).json()
        assert Decimal(detail_after["ledger_balance"]) == Decimal("10000.00") + expected_interest

        report = await LedgerPostingService.verify_ledger_invariants(app_db_session)
        assert report.passed is True


async def test_expired_hold_excluded_from_held_balance_and_blocks_release_capture(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust, _, csrf_c),
        _make_client(test_session_factory, role=UserRole.ADMIN) as (admin, _, csrf_a),
    ):
        acc = (
            await cust.post(
                "/api/v1/accounts",
                headers={CSRF_HEADER: csrf_c},
                json={"currency_code": "THB"},
            )
        ).json()
        acc_id = acc["id"]
        await cust.post(
            "/api/v1/transactions/deposits",
            headers={CSRF_HEADER: csrf_c, "Idempotency-Key": str(uuid4())},
            json={
                "destination_account_id": acc_id,
                "amount": "500.00",
                "currency_code": "THB",
                "category": "SALARY",
            },
        )

        hold_resp = await admin.post(
            f"/api/v1/admin/accounts/{acc_id}/holds",
            headers={CSRF_HEADER: csrf_a},
            json={"amount": "200.00", "reason": "Pending settlement"},
        )
        assert hold_resp.status_code == 201
        hold_id = UUID(hold_resp.json()["id"])

        # Backdate expires_at in DB to simulate natural expiration
        async with test_session_factory() as session:
            await session.execute(
                update(AccountHold)
                .where(AccountHold.id == hold_id)
                .values(expires_at=datetime.now(UTC) - timedelta(minutes=5))
            )
            await session.commit()

        acc_detail = (await cust.get(f"/api/v1/accounts/{acc_id}")).json()
        assert Decimal(acc_detail["held_balance"]) == Decimal("0.00")
        assert Decimal(acc_detail["available_balance"]) == Decimal("500.00")

        rel = await admin.post(
            f"/api/v1/admin/holds/{hold_id}/release",
            headers={CSRF_HEADER: csrf_a},
            json={"reason": "Late release"},
        )
        assert rel.status_code == 409

        cap = await admin.post(
            f"/api/v1/admin/holds/{hold_id}/capture",
            headers={CSRF_HEADER: csrf_a},
            json={"reason": "Late capture"},
        )
        assert cap.status_code == 409

        holds_list = (await admin.get(f"/api/v1/admin/accounts/{acc_id}/holds")).json()
        assert holds_list["items"][0]["status"] == "EXPIRED"

        # Customer RBAC: 403 on all /admin/accounts|holds|interest endpoints
        for resp in [
            await cust.get("/api/v1/admin/accounts"),
            await cust.get(f"/api/v1/admin/accounts/{acc_id}/holds"),
            await cust.post(
                f"/api/v1/admin/accounts/{acc_id}/holds",
                headers={CSRF_HEADER: csrf_c},
                json={"amount": "10.00", "reason": "Unauthorized hold"},
            ),
            await cust.post(
                f"/api/v1/admin/accounts/{acc_id}/fees",
                headers={CSRF_HEADER: csrf_c},
                json={"amount": "10.00", "description": "Unauthorized fee"},
            ),
            await cust.post(
                f"/api/v1/admin/holds/{hold_id}/release",
                headers={CSRF_HEADER: csrf_c},
                json={"reason": "Unauthorized release"},
            ),
            await cust.post(
                "/api/v1/admin/interest/run",
                headers={CSRF_HEADER: csrf_c},
                json={"period_start": "2021-01-01", "period_end": "2021-01-31"},
            ),
        ]:
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "AUTH_FORBIDDEN"
