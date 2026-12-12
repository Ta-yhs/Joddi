"""Integration, concurrency, and ledger invariant tests for scheduled & recurring transfers."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.enums import UserRole
from joddi.main import create_app
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER
from joddi.modules.identity.mfa import compute_totp_code
from joddi.modules.identity.models import User
from joddi.modules.ledger.service import LedgerPostingService
from joddi.modules.scheduled.models import ScheduledTransfer
from joddi.modules.scheduled.service import ScheduledTransferService


@pytest.fixture(autouse=True)
async def _cancel_lingering_schedules(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[None]:
    async with test_session_factory() as session:
        await session.execute(
            update(ScheduledTransfer)
            .where(ScheduledTransfer.status.in_(["ACTIVE", "PAUSED"]))
            .values(status="CANCELLED")
        )
        await session.commit()
    try:
        yield
    finally:
        async with test_session_factory() as session:
            await session.execute(
                update(ScheduledTransfer)
                .where(ScheduledTransfer.status.in_(["ACTIVE", "PAUSED"]))
                .values(status="CANCELLED")
            )
            await session.commit()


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
        email = f"sched-{role.value.lower()}-{uuid4().hex[:10]}@example.com"
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": "Scheduled User",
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


async def test_scheduled_one_time_step_up_mfa_and_concurrent_execution(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust_a, _, csrf_a),
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust_b, _, csrf_b),
        _make_client(test_session_factory, role=UserRole.ADMIN) as (admin_client, _, csrf_adm),
    ):
        acc_a_resp = await cust_a.post(
            "/api/v1/accounts",
            headers={CSRF_HEADER: csrf_a},
            json={"name": "Alice USD", "currency_code": "USD"},
        )
        assert acc_a_resp.status_code == 201
        acc_a = acc_a_resp.json()

        acc_b_resp = await cust_b.post(
            "/api/v1/accounts",
            headers={CSRF_HEADER: csrf_b},
            json={"name": "Bob USD", "currency_code": "USD"},
        )
        assert acc_b_resp.status_code == 201
        acc_b = acc_b_resp.json()

        dep = await cust_a.post(
            "/api/v1/transactions/deposits",
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": str(uuid4())},
            json={
                "destination_account_id": acc_a["id"],
                "amount": "1000.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
        )
        assert dep.status_code == 201

        future_dt = (datetime.now(UTC) + timedelta(hours=2)).isoformat()

        # Past date rejected
        past_resp = await cust_a.post(
            "/api/v1/scheduled-transfers",
            headers={CSRF_HEADER: csrf_a},
            json={
                "source_account_id": acc_a["id"],
                "destination_account_number": acc_b["account_number"],
                "amount": "10.00",
                "currency_code": "USD",
                "schedule_type": "ONE_TIME",
                "scheduled_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
            },
        )
        assert past_resp.status_code == 422

        # Above USD 250.00 threshold -> requires MFA enrollment first
        hi_unmfa = await cust_a.post(
            "/api/v1/scheduled-transfers",
            headers={CSRF_HEADER: csrf_a},
            json={
                "source_account_id": acc_a["id"],
                "destination_account_number": acc_b["account_number"],
                "amount": "300.00",
                "currency_code": "USD",
                "schedule_type": "ONE_TIME",
                "scheduled_at": future_dt,
            },
        )
        assert hi_unmfa.status_code == 403
        assert hi_unmfa.json()["error"]["code"] == "MFA_ENROLLMENT_REQUIRED"

        # Enroll TOTP MFA & authorize step-up token for SCHEDULED_TRANSFER
        setup = await cust_a.post("/api/v1/auth/mfa/totp/setup", headers={CSRF_HEADER: csrf_a})
        assert setup.status_code == 200
        secret = setup.json()["secret"]
        code1 = compute_totp_code(secret, int(datetime.now(UTC).timestamp()) // 30)
        verify_mfa = await cust_a.post(
            "/api/v1/auth/mfa/totp/verify-setup",
            headers={CSRF_HEADER: csrf_a},
            json={"code": code1},
        )
        assert verify_mfa.status_code == 200

        # Without step-up token -> 403 MFA_STEP_UP_REQUIRED
        hi_no_tok = await cust_a.post(
            "/api/v1/scheduled-transfers",
            headers={CSRF_HEADER: csrf_a},
            json={
                "source_account_id": acc_a["id"],
                "destination_account_number": acc_b["account_number"],
                "amount": "300.00",
                "currency_code": "USD",
                "schedule_type": "ONE_TIME",
                "scheduled_at": future_dt,
            },
        )
        assert hi_no_tok.status_code == 403
        assert hi_no_tok.json()["error"]["code"] == "MFA_STEP_UP_REQUIRED"

        # Step up with valid TOTP (different step or backup code!)
        backup_code = verify_mfa.json()["backup_codes"][0]
        step_up = await cust_a.post(
            "/api/v1/auth/mfa/step-up",
            headers={CSRF_HEADER: csrf_a},
            json={
                "code": backup_code,
                "action": "SCHEDULED_TRANSFER",
                "amount": "300.00",
                "currency_code": "USD",
            },
        )
        assert step_up.status_code == 200
        step_up_token = step_up.json()["step_up_token"]

        hi_ok = await cust_a.post(
            "/api/v1/scheduled-transfers",
            headers={CSRF_HEADER: csrf_a, "X-Step-Up-Token": step_up_token},
            json={
                "source_account_id": acc_a["id"],
                "destination_account_number": acc_b["account_number"],
                "amount": "300.00",
                "currency_code": "USD",
                "schedule_type": "ONE_TIME",
                "scheduled_at": future_dt,
                "description": "High value scheduled rent",
            },
        )
        assert hi_ok.status_code == 201
        sched_id = UUID(hi_ok.json()["id"])

        # Before due time -> processes 0
        dry = await admin_client.post(
            "/api/v1/admin/scheduled-transfers/process-due",
            headers={CSRF_HEADER: csrf_adm},
        )
        assert dry.status_code == 200
        assert dry.json()["processed"] == 0

        # Force due & race two workers concurrently -> must execute ONCE!
        async with test_session_factory() as session:
            await session.execute(
                update(ScheduledTransfer)
                .where(ScheduledTransfer.id == sched_id)
                .values(next_run_at=datetime.now(UTC) - timedelta(seconds=10))
            )
            await session.commit()

        res1, res2 = await asyncio.gather(
            ScheduledTransferService.process_due_transfers(test_session_factory),
            ScheduledTransferService.process_due_transfers(test_session_factory),
        )
        assert res1.succeeded + res2.succeeded == 1
        assert res1.failed + res2.failed == 0

        # Non-owner cannot cancel
        denied = await cust_b.patch(
            f"/api/v1/scheduled-transfers/{sched_id}",
            headers={CSRF_HEADER: csrf_b},
            json={"action": "CANCEL"},
        )
        assert denied.status_code == 404

        # Verify schedule is COMPLETED with 1 run, balances 700.00 & 300.00
        list_a = await cust_a.get("/api/v1/scheduled-transfers")
        assert list_a.status_code == 200
        row_a = list_a.json()["items"][0]
        assert row_a["status"] == "COMPLETED"
        assert len(row_a["recent_runs"]) == 1
        assert row_a["recent_runs"][0]["status"] == "SUCCEEDED"

        bal_a = await cust_a.get(f"/api/v1/accounts/{acc_a['id']}")
        bal_b = await cust_b.get(f"/api/v1/accounts/{acc_b['id']}")
        assert Decimal(bal_a.json()["ledger_balance"]) == Decimal("700.00")
        assert Decimal(bal_b.json()["ledger_balance"]) == Decimal("300.00")

        report = await LedgerPostingService.verify_ledger_invariants(app_db_session)
        assert report.passed is True


async def test_monthly_recurrence_clamping_pause_resume_and_insufficient_funds(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust_a, _, csrf_a),
        _make_client(test_session_factory, role=UserRole.CUSTOMER) as (cust_b, _, csrf_b),
    ):
        acc_a = (
            await cust_a.post(
                "/api/v1/accounts",
                headers={CSRF_HEADER: csrf_a},
                json={"name": "Alice Monthly", "currency_code": "USD"},
            )
        ).json()
        acc_b = (
            await cust_b.post(
                "/api/v1/accounts",
                headers={CSRF_HEADER: csrf_b},
                json={"name": "Bob Monthly", "currency_code": "USD"},
            )
        ).json()

        await cust_a.post(
            "/api/v1/transactions/deposits",
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": str(uuid4())},
            json={
                "destination_account_id": acc_a["id"],
                "amount": "150.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
        )

        # Create monthly day_of_month=31
        create_resp = await cust_a.post(
            "/api/v1/scheduled-transfers",
            headers={CSRF_HEADER: csrf_a},
            json={
                "source_account_id": acc_a["id"],
                "destination_account_number": acc_b["account_number"],
                "amount": "100.00",
                "currency_code": "USD",
                "schedule_type": "MONTHLY",
                "day_of_month": 31,
                "description": "Monthly rent",
            },
        )
        assert create_resp.status_code == 201
        sched_id = UUID(create_resp.json()["id"])

        # Anchor to 2026-01-31 09:00 Asia/Vientiane = 02:00 UTC
        jan31 = datetime(2026, 1, 31, 2, 0, tzinfo=UTC)
        async with test_session_factory() as session:
            await session.execute(
                update(ScheduledTransfer)
                .where(ScheduledTransfer.id == sched_id)
                .values(next_run_at=jan31)
            )
            await session.commit()

        # Execute Jan 31 -> clamps next_run_at to Feb 28 2026 02:00 UTC
        r_jan = await ScheduledTransferService.process_due_transfers(
            test_session_factory, now=jan31 + timedelta(minutes=1)
        )
        assert r_jan.succeeded == 1

        list_1 = (await cust_a.get("/api/v1/scheduled-transfers")).json()["items"][0]
        assert list_1["status"] == "ACTIVE"
        assert datetime.fromisoformat(list_1["next_run_at"]) == datetime(
            2026, 2, 28, 2, 0, tzinfo=UTC
        )

        # Feb 28: balance is now 50.00 < 100.00 -> fails gracefully with INSUFFICIENT_FUNDS,
        # advances next_run_at to Mar 31 (still day 31!) and increments failure_count=1
        feb28 = datetime(2026, 2, 28, 2, 0, tzinfo=UTC)
        r_feb = await ScheduledTransferService.process_due_transfers(
            test_session_factory, now=feb28 + timedelta(minutes=1)
        )
        assert r_feb.failed == 1

        list_2 = (await cust_a.get("/api/v1/scheduled-transfers")).json()["items"][0]
        assert list_2["failure_count"] == 1
        assert list_2["recent_runs"][0]["status"] == "FAILED"
        assert list_2["recent_runs"][0]["error_code"] == "INSUFFICIENT_FUNDS"
        assert datetime.fromisoformat(list_2["next_run_at"]) == datetime(
            2026, 3, 31, 2, 0, tzinfo=UTC
        )

        # Pause -> Resume -> Cancel
        paused = await cust_a.patch(
            f"/api/v1/scheduled-transfers/{sched_id}",
            headers={CSRF_HEADER: csrf_a},
            json={"action": "PAUSE"},
        )
        assert paused.status_code == 200
        assert paused.json()["status"] == "PAUSED"

        resumed = await cust_a.patch(
            f"/api/v1/scheduled-transfers/{sched_id}",
            headers={CSRF_HEADER: csrf_a},
            json={"action": "RESUME"},
        )
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "ACTIVE"
        assert resumed.json()["failure_count"] == 0

        cancelled = await cust_a.patch(
            f"/api/v1/scheduled-transfers/{sched_id}",
            headers={CSRF_HEADER: csrf_a},
            json={"action": "CANCEL"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "CANCELLED"

        bad_pause = await cust_a.patch(
            f"/api/v1/scheduled-transfers/{sched_id}",
            headers={CSRF_HEADER: csrf_a},
            json={"action": "PAUSE"},
        )
        assert bad_pause.status_code == 409

        report = await LedgerPostingService.verify_ledger_invariants(app_db_session)
        assert report.passed is True


async def test_paused_expired_one_time_schedule_executes_when_resumed_and_supports_idempotency(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_client(test_session_factory) as (cust_a, _, csrf_a),
        _make_client(test_session_factory) as (cust_b, _, csrf_b),
    ):
        acc_a = (
            await cust_a.post(
                "/api/v1/accounts", headers={CSRF_HEADER: csrf_a}, json={"currency_code": "THB"}
            )
        ).json()
        acc_b = (
            await cust_b.post(
                "/api/v1/accounts", headers={CSRF_HEADER: csrf_b}, json={"currency_code": "THB"}
            )
        ).json()

        # Idempotent creation: same Idempotency-Key returns same schedule ID
        idem_key = str(uuid4())
        scheduled_at = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        payload = {
            "source_account_id": acc_a["id"],
            "destination_account_number": acc_b["account_number"],
            "amount": "150.00",
            "currency_code": "THB",
            "schedule_type": "ONE_TIME",
            "scheduled_at": scheduled_at,
            "description": "One-time idempotent test",
        }
        c1 = await cust_a.post(
            "/api/v1/scheduled-transfers",
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": idem_key},
            json=payload,
        )
        c2 = await cust_a.post(
            "/api/v1/scheduled-transfers",
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": idem_key},
            json=payload,
        )
        assert c1.status_code == 201
        assert c2.status_code == 201
        assert c1.headers.get("Idempotency-Replayed") is None
        assert c2.headers.get("Idempotency-Replayed") == "true"
        assert c1.json()["id"] == c2.json()["id"]
        sched_id = UUID(c1.json()["id"])

        # Pause while ACTIVE, let scheduled window pass (backdate next_run_at), fund & resume
        paused = await cust_a.patch(
            f"/api/v1/scheduled-transfers/{sched_id}",
            headers={CSRF_HEADER: csrf_a},
            json={"action": "PAUSE"},
        )
        assert paused.status_code == 200
        assert paused.json()["status"] == "PAUSED"

        past_run = datetime.now(UTC) - timedelta(hours=2)
        async with test_session_factory() as session:
            await session.execute(
                update(ScheduledTransfer)
                .where(ScheduledTransfer.id == sched_id)
                .values(next_run_at=past_run)
            )
            await session.commit()

        await cust_a.post(
            "/api/v1/transactions/deposits",
            headers={CSRF_HEADER: csrf_a, "Idempotency-Key": str(uuid4())},
            json={
                "destination_account_id": acc_a["id"],
                "amount": "500.00",
                "currency_code": "THB",
                "category": "SALARY",
            },
        )

        resumed = await cust_a.patch(
            f"/api/v1/scheduled-transfers/{sched_id}",
            headers={CSRF_HEADER: csrf_a},
            json={"action": "RESUME"},
        )
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "ACTIVE"

        ok_res = await ScheduledTransferService.process_due_transfers(
            test_session_factory,
            now=datetime.now(UTC) + timedelta(seconds=5),
        )
        assert ok_res.succeeded == 1
        b_detail = (await cust_b.get(f"/api/v1/accounts/{acc_b['id']}")).json()
        assert Decimal(b_detail["ledger_balance"]) == Decimal("150.00")
