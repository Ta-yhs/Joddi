"""Integration & Financial Integrity Tests FIT-6, FIT-8, Freeze/Unfreeze, Audit Viewer & RBAC."""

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
from joddi.modules.accounts.models import Account
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER
from joddi.modules.identity.models import User
from joddi.modules.ledger.models import JournalEntry, LedgerEntry
from joddi.modules.ledger.service import LedgerPostingService


@asynccontextmanager
async def _make_user_client(
    test_session_factory: async_sessionmaker[AsyncSession],
    *,
    role: UserRole = UserRole.CUSTOMER,
    display_name: str = "Test User",
) -> AsyncIterator[tuple[AsyncClient, str, str]]:
    """Create an isolated authenticated client (CUSTOMER or ADMIN)."""

    async def _override_db() -> AsyncSession:  # type: ignore[misc]
        async with test_session_factory() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_db_session_factory] = lambda: test_session_factory

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        email = f"{role.value.lower()}-{uuid4().hex[:10]}@example.com"
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": display_name,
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
        csrf_token = client.cookies.get(CSRF_COOKIE)
        assert csrf_token is not None
        yield client, user_id, csrf_token


def _idem_headers(csrf_token: str, idem_key: str | None = None) -> dict[str, str]:
    return {CSRF_HEADER: csrf_token, "Idempotency-Key": idem_key or str(uuid4())}


# -----------------------------------------------------------------------------
# FIT-6: Admin Compensating Reversals (Transfer, Deposit, Withdrawal, Edge Cases)
# -----------------------------------------------------------------------------
async def test_fit6_admin_reversal_compensating_journal_and_rules(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    """FIT-6: Compensating journal mirrors original, leaves originals untouched, guards rules."""
    async with (
        _make_user_client(
            test_session_factory, role=UserRole.CUSTOMER, display_name="Sender A"
        ) as (client_a, _, csrf_a),
        _make_user_client(
            test_session_factory, role=UserRole.CUSTOMER, display_name="Receiver B"
        ) as (client_b, _, csrf_b),
        _make_user_client(test_session_factory, role=UserRole.ADMIN, display_name="Ops Admin") as (
            admin_client,
            _,
            csrf_admin,
        ),
    ):
        acc_a = (
            await client_a.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_a}
            )
        ).json()
        acc_b = (
            await client_b.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()

        # Deposit 1000.00 THB to A
        dep = (
            await client_a.post(
                "/api/v1/transactions/deposits",
                json={
                    "destination_account_id": acc_a["id"],
                    "amount": "1000.00",
                    "currency_code": "THB",
                    "category": "SALARY",
                },
                headers=_idem_headers(csrf_a),
            )
        ).json()

        # Transfer 400.00 THB from A -> B
        tr = (
            await client_a.post(
                "/api/v1/transactions/transfers",
                json={
                    "source_account_id": acc_a["id"],
                    "destination_account_number": acc_b["account_number"],
                    "amount": "400.00",
                    "currency_code": "THB",
                    "category": "TRANSFER",
                    "memo": "Wrong amount sent",
                },
                headers=_idem_headers(csrf_a),
            )
        ).json()
        tr_id = tr["id"]

        # Snapshot original journal & ledger lines before reversal
        orig_journal = (
            await app_db_session.execute(
                select(JournalEntry).where(JournalEntry.transaction_id == UUID(tr_id))
            )
        ).scalar_one()
        orig_journal_id = orig_journal.id
        orig_lines_before = list(
            (
                await app_db_session.execute(
                    select(LedgerEntry)
                    .where(LedgerEntry.journal_entry_id == orig_journal_id)
                    .order_by(LedgerEntry.side.asc())
                )
            )
            .scalars()
            .all()
        )
        orig_snapshot = [
            (line.id, line.side, line.amount, line.account_id) for line in orig_lines_before
        ]

        # 1. Admin reverses the transfer (with Idempotency-Key)
        rev_key = str(uuid4())
        rev_resp = await admin_client.post(
            f"/api/v1/admin/transactions/{tr_id}/reverse",
            json={"reason": "Customer reported accidental duplicate transfer"},
            headers=_idem_headers(csrf_admin, rev_key),
        )
        assert rev_resp.status_code == 201
        rev_body = rev_resp.json()
        assert rev_body["original_transaction_status"] == "REVERSED"
        rev_txn_id = rev_body["reversal_transaction"]["id"]
        assert rev_body["reversal_transaction"]["type"] == "REVERSAL"
        assert rev_body["reversal_transaction"]["reversed_transaction_id"] == tr_id

        # Idempotent replay returns identical reversal with Idempotency-Replayed: true
        replay = await admin_client.post(
            f"/api/v1/admin/transactions/{tr_id}/reverse",
            json={"reason": "Customer reported accidental duplicate transfer"},
            headers=_idem_headers(csrf_admin, rev_key),
        )
        assert replay.status_code == 201
        assert replay.headers.get("Idempotency-Replayed") == "true"
        assert replay.json()["reversal_transaction"]["id"] == rev_txn_id

        # Balances returned to exact pre-transfer state (A=1000.00, B=0.00)
        bal_a = (await client_a.get(f"/api/v1/accounts/{acc_a['id']}")).json()["ledger_balance"]
        bal_b = (await client_b.get(f"/api/v1/accounts/{acc_b['id']}")).json()["ledger_balance"]
        assert bal_a == "1000.00"
        assert bal_b == "0.00"

        # Original ledger lines are completely untouched; compensating journal links to original
        app_db_session.expire_all()
        orig_lines_after = list(
            (
                await app_db_session.execute(
                    select(LedgerEntry)
                    .where(LedgerEntry.journal_entry_id == orig_journal_id)
                    .order_by(LedgerEntry.side.asc())
                )
            )
            .scalars()
            .all()
        )
        assert [
            (line.id, line.side, line.amount, line.account_id) for line in orig_lines_after
        ] == orig_snapshot

        comp_journal = (
            await app_db_session.execute(
                select(JournalEntry).where(JournalEntry.transaction_id == UUID(rev_txn_id))
            )
        ).scalar_one()
        assert comp_journal.reversed_journal_id == orig_journal_id

        # Customer receipt reflects REVERSED status and linked reversal_transaction_id
        receipt = (await client_a.get(f"/api/v1/transactions/{tr_id}")).json()
        assert receipt["status"] == "REVERSED"
        assert receipt["reversal_transaction_id"] == rev_txn_id

        # 2. Reversing the same transaction twice -> 409 TRANSACTION_ALREADY_REVERSED
        dup_rev = await admin_client.post(
            f"/api/v1/admin/transactions/{tr_id}/reverse",
            json={"reason": "Attempt second reversal"},
            headers=_idem_headers(csrf_admin),
        )
        assert dup_rev.status_code == 409
        assert dup_rev.json()["error"]["code"] == "TRANSACTION_ALREADY_REVERSED"

        # 3. Reversing a REVERSAL transaction -> 422 REVERSAL_NOT_ALLOWED
        rev_of_rev = await admin_client.post(
            f"/api/v1/admin/transactions/{rev_txn_id}/reverse",
            json={"reason": "Attempt reversing a reversal"},
            headers=_idem_headers(csrf_admin),
        )
        assert rev_of_rev.status_code == 422
        assert rev_of_rev.json()["error"]["code"] == "REVERSAL_NOT_ALLOWED"

        # 4. Transfer reversal rejected when destination lacks funds (FIT-6)
        tr2 = (
            await client_a.post(
                "/api/v1/transactions/transfers",
                json={
                    "source_account_id": acc_a["id"],
                    "destination_account_number": acc_b["account_number"],
                    "amount": "300.00",
                    "currency_code": "THB",
                    "category": "TRANSFER",
                },
                headers=_idem_headers(csrf_a),
            )
        ).json()
        # Receiver B withdraws 200.00, leaving only 100.00 < 300.00
        wd_b = (
            await client_b.post(
                "/api/v1/transactions/withdrawals",
                json={
                    "source_account_id": acc_b["id"],
                    "amount": "200.00",
                    "currency_code": "THB",
                    "category": "SHOPPING",
                },
                headers=_idem_headers(csrf_b),
            )
        ).json()

        insuff_rev = await admin_client.post(
            f"/api/v1/admin/transactions/{tr2['id']}/reverse",
            json={"reason": "Should fail due to insufficient destination funds"},
            headers=_idem_headers(csrf_admin),
        )
        assert insuff_rev.status_code == 422
        assert insuff_rev.json()["error"]["code"] == "INSUFFICIENT_FUNDS"

        # 5. Reverse withdrawal on B (restores 200.00 to B), then reverse transfer tr2, then dep
        rev_wd = await admin_client.post(
            f"/api/v1/admin/transactions/{wd_b['id']}/reverse",
            json={"reason": "Reverse ATM withdrawal error"},
            headers=_idem_headers(csrf_admin),
        )
        assert rev_wd.status_code == 201
        rev_tr2 = await admin_client.post(
            f"/api/v1/admin/transactions/{tr2['id']}/reverse",
            json={"reason": "Now B has sufficient funds"},
            headers=_idem_headers(csrf_admin),
        )
        assert rev_tr2.status_code == 201
        rev_dep = await admin_client.post(
            f"/api/v1/admin/transactions/{dep['id']}/reverse",
            json={"reason": "Reverse initial simulated deposit"},
            headers=_idem_headers(csrf_admin),
        )
        assert rev_dep.status_code == 201

        assert (await client_a.get(f"/api/v1/accounts/{acc_a['id']}")).json()[
            "ledger_balance"
        ] == "0.00"
        assert (await client_b.get(f"/api/v1/accounts/{acc_b['id']}")).json()[
            "ledger_balance"
        ] == "0.00"

        report = await LedgerPostingService.verify_ledger_invariants(app_db_session)
        assert report.passed, report.discrepancies


# -----------------------------------------------------------------------------
# FIT-8: Reconciliation Passes on Valid Data & Detects Injected Discrepancy
# -----------------------------------------------------------------------------
async def test_fit8_reconciliation_pass_and_discrepancy_detection(
    test_session_factory: async_sessionmaker[AsyncSession],
    migrator_db_session: AsyncSession,
) -> None:
    """FIT-8: Reconciliation passes cleanly on valid books and catches injected DB discrepancy."""
    async with (
        _make_user_client(
            test_session_factory, role=UserRole.CUSTOMER, display_name="Recon User"
        ) as (cust_client, _, csrf_c),
        _make_user_client(
            test_session_factory, role=UserRole.ADMIN, display_name="Recon Admin"
        ) as (admin_client, _, csrf_admin),
    ):
        acc = (
            await cust_client.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_c}
            )
        ).json()
        await cust_client.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc["id"],
                "amount": "100.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers=_idem_headers(csrf_c),
        )

        # 1. Clean state -> PASSED
        pass_resp = await admin_client.post(
            "/api/v1/admin/reconciliations",
            headers={CSRF_HEADER: csrf_admin},
        )
        assert pass_resp.status_code == 201
        pass_run = pass_resp.json()
        assert pass_run["status"] == "PASSED"
        assert pass_run["run_type"] == "ON_DEMAND"
        assert pass_run["discrepancies"] is None
        assert pass_run["checks_summary"]["I1_journal_balance"]["passed"] is True
        assert pass_run["checks_summary"]["I2_account_balance_consistency"]["passed"] is True
        assert pass_run["checks_summary"]["I3_system_conservation"]["passed"] is True

        # Fetch single run and paginated list
        fetched = await admin_client.get(f"/api/v1/admin/reconciliations/{pass_run['id']}")
        assert fetched.status_code == 200
        assert fetched.json()["id"] == pass_run["id"]

        listed = await admin_client.get("/api/v1/admin/reconciliations", params={"limit": 5})
        assert listed.status_code == 200
        assert any(item["id"] == pass_run["id"] for item in listed.json()["items"])

        # 2. Inject artificial discrepancy via privileged role (+1.00 USD without ledger line)
        acc_uuid = UUID(acc["id"])
        try:
            await migrator_db_session.execute(
                update(Account)
                .where(Account.id == acc_uuid)
                .values(ledger_balance=Decimal("101.0000"))
            )
            await migrator_db_session.commit()

            fail_resp = await admin_client.post(
                "/api/v1/admin/reconciliations",
                headers={CSRF_HEADER: csrf_admin},
            )
            assert fail_resp.status_code == 201
            fail_run = fail_resp.json()
            assert fail_run["status"] == "DISCREPANCY"
            assert fail_run["checks_summary"]["I2_account_balance_consistency"]["passed"] is False
            assert fail_run["checks_summary"]["I3_system_conservation"]["passed"] is False
            invariants_found = {d["invariant"] for d in fail_run["discrepancies"]}
            assert {"I-2", "I-3"}.issubset(invariants_found)
        finally:
            # Always restore exact ledger balance so joddi_test stays balanced
            await migrator_db_session.execute(
                update(Account)
                .where(Account.id == acc_uuid)
                .values(ledger_balance=Decimal("100.0000"))
            )
            await migrator_db_session.commit()


# -----------------------------------------------------------------------------
# Freeze / Unfreeze, Admin Search, Audit Log Viewer & RBAC Enforcement
# -----------------------------------------------------------------------------
async def test_admin_freeze_unfreeze_search_audit_viewer_and_rbac(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_user_client(
            test_session_factory, role=UserRole.CUSTOMER, display_name="Regular Customer"
        ) as (cust_client, cust_id, csrf_c),
        _make_user_client(
            test_session_factory, role=UserRole.ADMIN, display_name="Platform Admin"
        ) as (admin_client, admin_id, csrf_admin),
    ):
        acc = (
            await cust_client.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_c}
            )
        ).json()
        dep = (
            await cust_client.post(
                "/api/v1/transactions/deposits",
                json={
                    "destination_account_id": acc["id"],
                    "amount": "500.00",
                    "currency_code": "THB",
                    "category": "SALARY",
                },
                headers=_idem_headers(csrf_c),
            )
        ).json()

        # RBAC: Customer is denied on every /api/v1/admin/* endpoint (403 AUTH_FORBIDDEN)
        rbac_checks = [
            await cust_client.get("/api/v1/admin/transactions"),
            await cust_client.post(
                f"/api/v1/admin/transactions/{dep['id']}/reverse",
                json={"reason": "Customer trying admin reversal"},
                headers=_idem_headers(csrf_c),
            ),
            await cust_client.post(
                f"/api/v1/admin/accounts/{acc['id']}/freeze",
                json={"reason": "Customer trying freeze"},
                headers={CSRF_HEADER: csrf_c},
            ),
            await cust_client.post(
                "/api/v1/admin/reconciliations",
                headers={CSRF_HEADER: csrf_c},
            ),
            await cust_client.get("/api/v1/admin/audit-logs"),
        ]
        for resp in rbac_checks:
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "AUTH_FORBIDDEN"

        # Freeze account -> blocks customer withdrawal
        frz = await admin_client.post(
            f"/api/v1/admin/accounts/{acc['id']}/freeze",
            json={"reason": "Compliance investigation hold"},
            headers={CSRF_HEADER: csrf_admin},
        )
        assert frz.status_code == 200
        assert frz.json()["status"] == "FROZEN"

        # Freezing an already FROZEN account -> 409 ACCOUNT_INVALID_STATE
        dup_frz = await admin_client.post(
            f"/api/v1/admin/accounts/{acc['id']}/freeze",
            json={"reason": "Duplicate freeze"},
            headers={CSRF_HEADER: csrf_admin},
        )
        assert dup_frz.status_code == 409

        # Unfreeze -> ACTIVE
        unfrz = await admin_client.post(
            f"/api/v1/admin/accounts/{acc['id']}/unfreeze",
            json={"reason": "Investigation cleared"},
            headers={CSRF_HEADER: csrf_admin},
        )
        assert unfrz.status_code == 200
        assert unfrz.json()["status"] == "ACTIVE"

        # Admin transaction search by user_id
        txns = await admin_client.get(
            "/api/v1/admin/transactions", params={"user_id": cust_id, "limit": 10}
        )
        assert txns.status_code == 200
        assert any(t["id"] == dep["id"] for t in txns.json()["items"])

        # Audit log viewer filters by actor_id & action and redacts account numbers
        logs = await admin_client.get(
            "/api/v1/admin/audit-logs",
            params={"actor_id": admin_id, "action": "FREEZE_ACCOUNT"},
        )
        assert logs.status_code == 200
        items = logs.json()["items"]
        assert len(items) == 1
        assert items[0]["details"]["account_number"].startswith("****")
        assert items[0]["details"]["reason"] == "Compliance investigation hold"


async def test_fx_reversal_audit_currency_and_repeatable_read_reconciliation(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_user_client(
            test_session_factory, role=UserRole.CUSTOMER, display_name="FX Rev Sender"
        ) as (sender, _, csrf_s),
        _make_user_client(
            test_session_factory, role=UserRole.CUSTOMER, display_name="FX Rev Recip"
        ) as (recip, _, csrf_r),
        _make_user_client(
            test_session_factory, role=UserRole.ADMIN, display_name="FX Rev Admin"
        ) as (admin, admin_id, csrf_a),
    ):
        acc_usd = (
            await sender.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_s}
            )
        ).json()
        acc_thb = (
            await recip.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_r}
            )
        ).json()

        await sender.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc_usd["id"],
                "amount": "200.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers=_idem_headers(csrf_s),
        )
        xfer = (
            await sender.post(
                "/api/v1/transactions/transfers",
                json={
                    "source_account_id": acc_usd["id"],
                    "destination_account_number": acc_thb["account_number"],
                    "amount": "100.00",
                    "currency_code": "USD",
                    "category": "TRANSFER",
                },
                headers=_idem_headers(csrf_s),
            )
        ).json()

        rev = await admin.post(
            f"/api/v1/admin/transactions/{xfer['id']}/reverse",
            json={"reason": "FX compliance reversal test"},
            headers=_idem_headers(csrf_a),
        )
        assert rev.status_code == 201
        rev_txn = rev.json()["reversal_transaction"]
        assert rev_txn["currency_code"] == "THB"

        logs = (
            await admin.get(
                "/api/v1/admin/audit-logs",
                params={"actor_id": admin_id, "action": "REVERSE_TXN"},
            )
        ).json()["items"]
        assert any(
            item["details"].get("reversal_transaction_id") == rev_txn["id"]
            and item["details"].get("currency_code") == "THB"
            for item in logs
        )

        recon = await admin.post(
            "/api/v1/admin/reconciliations",
            headers={CSRF_HEADER: csrf_a},
        )
        assert recon.status_code == 201
        assert recon.json()["status"] == "PASSED"
        assert recon.json()["discrepancies"] is None
        assert recon.json()["checks_summary"]["I1_journal_balance"]["passed"] is True
        assert recon.json()["checks_summary"]["I2_account_balance_consistency"]["passed"] is True
        assert recon.json()["checks_summary"]["I3_system_conservation"]["passed"] is True
