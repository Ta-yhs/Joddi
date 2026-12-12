"""Functional and Anti-IDOR (AC-02) integration tests for Accounts & Transactions."""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.enums import AccountStatus, AuditResult, IdempotencyStatus
from joddi.main import create_app
from joddi.modules.accounts.models import Account
from joddi.modules.accounts.service import verify_luhn_check_digit
from joddi.modules.audit.models import AuditLog
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER
from joddi.modules.ledger.models import JournalEntry, LedgerEntry
from joddi.modules.transactions.idempotency import compute_request_hash
from joddi.modules.transactions.models import IdempotencyKey


@asynccontextmanager
async def _make_customer_client(
    test_session_factory: async_sessionmaker[AsyncSession],
    *,
    display_name: str = "Somchai Prasert",
) -> AsyncIterator[tuple[AsyncClient, str, str]]:
    """Create an isolated authenticated customer client yielding (client, user_id, csrf_token)."""

    async def _override_db() -> AsyncSession:  # type: ignore[misc]
        async with test_session_factory() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_db_session_factory] = lambda: test_session_factory

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        email = f"cust-{uuid4().hex[:10]}@example.com"
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": display_name,
                "preferred_language": "th",
                "timezone": "Asia/Vientiane",
            },
        )
        assert reg.status_code == 201
        user_id: str = reg.json()["user"]["id"]

        login = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "StrongPassword!2026"},
        )
        assert login.status_code == 200
        csrf_token = client.cookies.get(CSRF_COOKIE)
        assert csrf_token is not None
        yield client, user_id, csrf_token


def _money_headers(csrf_token: str, idem_key: str | None = None) -> dict[str, str]:
    return {
        CSRF_HEADER: csrf_token,
        "Idempotency-Key": idem_key or str(uuid4()),
    }


# -----------------------------------------------------------------------------
# FR-ACC-001 & FR-ACC-002: Account Lifecycle, Luhn Check Digit, Max 5, Lookup
# -----------------------------------------------------------------------------
async def test_account_lifecycle_max_five_and_luhn_check_digit(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _make_customer_client(test_session_factory, display_name="Nattapong Srisuk") as (
        client,
        _,
        csrf,
    ):
        created_ids: list[str] = []
        created_numbers: list[str] = []
        for ccy in ("THB", "USD", "LAK", "THB", "USD"):
            r = await client.post(
                "/api/v1/accounts",
                json={"currency_code": ccy},
                headers={CSRF_HEADER: csrf},
            )
            assert r.status_code == 201
            body = r.json()
            assert body["simulated"] is True
            assert body["status"] == "ACTIVE"
            assert verify_luhn_check_digit(body["account_number"])
            created_ids.append(body["id"])
            created_numbers.append(body["account_number"])

        # 6th open account rejected (422 MAX_ACCOUNTS_REACHED)
        sixth = await client.post(
            "/api/v1/accounts",
            json={"currency_code": "THB"},
            headers={CSRF_HEADER: csrf},
        )
        assert sixth.status_code == 422
        assert sixth.json()["error"]["code"] == "MAX_ACCOUNTS_REACHED"

        # List accounts returns per-currency totals (never summing across currencies)
        listing = await client.get("/api/v1/accounts")
        assert listing.status_code == 200
        assert len(listing.json()["accounts"]) == 5
        assert listing.json()["totals_by_currency"] == {"THB": "0.00", "USD": "0.00", "LAK": "0"}

        # Lookup returns masked recipient display name
        lookup = await client.get(
            "/api/v1/accounts/lookup", params={"account_number": created_numbers[0]}
        )
        assert lookup.status_code == 200
        assert lookup.json() == {
            "account_number": created_numbers[0],
            "currency_code": "THB",
            "recipient_display_name": "Nattapong S.",
            "can_receive": True,
        }

        # Deposit into first account -> closing non-zero balance fails with 409
        dep = await client.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": created_ids[0],
                "amount": "100.00",
                "currency_code": "THB",
                "category": "SALARY",
            },
            headers=_money_headers(csrf),
        )
        assert dep.status_code == 201

        non_zero_close = await client.post(
            f"/api/v1/accounts/{created_ids[0]}/close",
            headers={CSRF_HEADER: csrf},
        )
        assert non_zero_close.status_code == 409
        assert non_zero_close.json()["error"]["code"] == "ACCOUNT_NON_ZERO_BALANCE"

        # Closing zero-balance account succeeds and frees a slot for opening a new one
        zero_close = await client.post(
            f"/api/v1/accounts/{created_ids[1]}/close",
            headers={CSRF_HEADER: csrf},
        )
        assert zero_close.status_code == 200
        assert zero_close.json()["status"] == "CLOSED"
        assert zero_close.json()["closed_at"] is not None

        reopen_slot = await client.post(
            "/api/v1/accounts",
            json={"currency_code": "LAK"},
            headers={CSRF_HEADER: csrf},
        )
        assert reopen_slot.status_code == 201


# -----------------------------------------------------------------------------
# FR-TXN-001..003 & FR-LED-001: Deposit, Withdrawal, Transfer, Limits, Precision
# -----------------------------------------------------------------------------
async def test_deposit_withdrawal_transfer_ledger_and_pagination(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_customer_client(test_session_factory, display_name="Alice A.") as (
            client_a,
            _,
            csrf_a,
        ),
        _make_customer_client(test_session_factory, display_name="Bob B.") as (
            client_b,
            _,
            csrf_b,
        ),
    ):
        acc_a = (
            await client_a.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_a}
            )
        ).json()
        acc_a_lak = (
            await client_a.post(
                "/api/v1/accounts", json={"currency_code": "LAK"}, headers={CSRF_HEADER: csrf_a}
            )
        ).json()
        acc_b = (
            await client_b.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()

        # LAK rejects fractional decimal places (CUR-1)
        bad_lak = await client_a.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc_a_lak["id"],
                "amount": "1000.50",
                "currency_code": "LAK",
                "category": "OTHER",
            },
            headers=_money_headers(csrf_a),
        )
        assert bad_lak.status_code == 422
        assert bad_lak.json()["error"]["code"] == "VALIDATION_ERROR"

        # 1. Deposit 5000.00 THB to A
        dep = await client_a.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc_a["id"],
                "amount": "5000.00",
                "currency_code": "THB",
                "category": "SALARY",
                "memo": "Payroll",
            },
            headers=_money_headers(csrf_a),
        )
        assert dep.status_code == 201
        dep_body = dep.json()
        assert dep_body["type"] == "DEPOSIT"
        assert dep_body["status"] == "COMPLETED"
        assert dep_body["amount"] == "5000.00"
        assert dep_body["simulated"] is True

        # 2. Withdraw 1200.50 THB from A
        wd = await client_a.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc_a["id"],
                "amount": "1200.50",
                "currency_code": "THB",
                "category": "FOOD",
                "memo": "Lunch",
            },
            headers=_money_headers(csrf_a),
        )
        assert wd.status_code == 201

        # 3. Transfer 850.25 THB from A -> B
        tr = await client_a.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_a["id"],
                "destination_account_number": acc_b["account_number"],
                "amount": "850.25",
                "currency_code": "THB",
                "category": "TRANSFER",
                "memo": "Dinner split",
            },
            headers=_money_headers(csrf_a),
        )
        assert tr.status_code == 201
        tr_id = tr.json()["id"]

        # Verify journal & 2 balanced ledger lines in PostgreSQL for the transfer
        journal = (
            await app_db_session.execute(
                select(JournalEntry).where(JournalEntry.transaction_id == UUID(tr_id))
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
        assert len(lines) == 2
        sides = {line.side: line for line in lines}
        assert sides["DEBIT"].account_id == UUID(acc_a["id"])
        assert sides["CREDIT"].account_id == UUID(acc_b["id"])
        assert sides["DEBIT"].amount == sides["CREDIT"].amount

        # Check balances and daily outgoing usage via GET /accounts/{id}
        detail_a = (await client_a.get(f"/api/v1/accounts/{acc_a['id']}")).json()
        assert detail_a["ledger_balance"] == "2949.25"
        assert detail_a["limits"]["daily_outgoing_used"] == "2050.75"
        assert detail_a["limits"]["daily_outgoing_remaining"] == "62949.25"

        detail_b = (await client_b.get(f"/api/v1/accounts/{acc_b['id']}")).json()
        assert detail_b["ledger_balance"] == "850.25"

        # Requesting wrong source currency is rejected (CUR-1)
        wrong_ccy = await client_a.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_a_lak["id"],
                "destination_account_number": acc_b["account_number"],
                "amount": "100.00",
                "currency_code": "THB",
                "category": "TRANSFER",
            },
            headers=_money_headers(csrf_a),
        )
        assert wrong_ccy.status_code == 422
        assert wrong_ccy.json()["error"]["code"] == "CURRENCY_MISMATCH"

        # Same-account transfer rejected
        same_acc = await client_a.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_a["id"],
                "destination_account_number": acc_a["account_number"],
                "amount": "10.00",
                "currency_code": "THB",
                "category": "TRANSFER",
            },
            headers=_money_headers(csrf_a),
        )
        assert same_acc.status_code == 422
        assert same_acc.json()["error"]["code"] == "SAME_ACCOUNT_TRANSFER"

        # Per-transaction limit exceeded (> 32,000 THB)
        over_limit = await client_a.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc_a["id"],
                "amount": "35000.00",
                "currency_code": "THB",
                "category": "OTHER",
            },
            headers=_money_headers(csrf_a),
        )
        assert over_limit.status_code == 422
        assert over_limit.json()["error"]["code"] == "LIMIT_EXCEEDED"

        # Cursor pagination (limit=2 over 3 COMPLETED + 1 FAILED = 4 txns on A)
        page1 = (
            await client_a.get(
                "/api/v1/transactions",
                params={
                    "account_id": acc_a["id"],
                    "status": "COMPLETED",
                    "limit": 2,
                    "from_date": date.today().isoformat(),
                },
            )
        ).json()
        assert len(page1["items"]) == 2
        assert page1["pagination"]["has_more"] is True
        assert page1["pagination"]["next_cursor"] is not None

        page2 = (
            await client_a.get(
                "/api/v1/transactions",
                params={
                    "account_id": acc_a["id"],
                    "status": "COMPLETED",
                    "limit": 2,
                    "cursor": page1["pagination"]["next_cursor"],
                },
            )
        ).json()
        assert len(page2["items"]) == 1
        assert page2["pagination"]["has_more"] is False

        # Receipt detail includes masked account numbers and journal summary
        receipt = (await client_a.get(f"/api/v1/transactions/{tr_id}")).json()
        assert receipt["source_account_number_masked"].startswith("****")
        assert receipt["destination_account_number_masked"].startswith("****")
        assert receipt["journal_entry"]["id"] == str(journal.id)


async def test_frozen_account_blocks_debits_but_allows_incoming_credits(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_customer_client(test_session_factory, display_name="Frozen A") as (
            client_a,
            _,
            csrf_a,
        ),
        _make_customer_client(test_session_factory, display_name="Sender B") as (
            client_b,
            _,
            csrf_b,
        ),
    ):
        acc_a = (
            await client_a.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_a}
            )
        ).json()
        acc_b = (
            await client_b.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()

        # Fund both accounts
        await client_a.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc_a["id"],
                "amount": "200.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers=_money_headers(csrf_a),
        )
        await client_b.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc_b["id"],
                "amount": "200.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers=_money_headers(csrf_b),
        )

        # Freeze Account A
        await app_db_session.execute(
            update(Account)
            .where(Account.id == UUID(acc_a["id"]))
            .values(status=AccountStatus.FROZEN.value)
        )
        await app_db_session.commit()

        # Outgoing withdrawal from FROZEN A -> 409 ACCOUNT_INVALID_STATE
        wd = await client_a.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc_a["id"],
                "amount": "50.00",
                "currency_code": "USD",
                "category": "OTHER",
            },
            headers=_money_headers(csrf_a),
        )
        assert wd.status_code == 409
        assert wd.json()["error"]["code"] == "ACCOUNT_INVALID_STATE"

        # Incoming transfer from B -> FROZEN A succeeds (SRS Section 5.6)
        inc = await client_b.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_b["id"],
                "destination_account_number": acc_a["account_number"],
                "amount": "75.00",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers=_money_headers(csrf_b),
        )
        assert inc.status_code == 201


# -----------------------------------------------------------------------------
# AC-02 & RBAC-2: Cross-Customer IDOR Protection Across All Resource Endpoints
# -----------------------------------------------------------------------------
async def test_cross_customer_idor_blocked_and_audited(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with (
        _make_customer_client(test_session_factory, display_name="Victim A") as (
            client_a,
            _,
            csrf_a,
        ),
        _make_customer_client(test_session_factory, display_name="Attacker B") as (
            client_b,
            user_b_id,
            csrf_b,
        ),
    ):
        acc_a = (
            await client_a.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_a}
            )
        ).json()
        acc_b = (
            await client_b.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()
        dep_a = (
            await client_a.post(
                "/api/v1/transactions/deposits",
                json={
                    "destination_account_id": acc_a["id"],
                    "amount": "150.00",
                    "currency_code": "USD",
                    "category": "SALARY",
                },
                headers=_money_headers(csrf_a),
            )
        ).json()

        # Attacker B tries every resource endpoint against Victim A's account & transaction
        attempts = [
            await client_b.get(f"/api/v1/accounts/{acc_a['id']}"),
            await client_b.post(
                f"/api/v1/accounts/{acc_a['id']}/close", headers={CSRF_HEADER: csrf_b}
            ),
            await client_b.post(
                "/api/v1/transactions/deposits",
                json={
                    "destination_account_id": acc_a["id"],
                    "amount": "10.00",
                    "currency_code": "USD",
                    "category": "OTHER",
                },
                headers=_money_headers(csrf_b),
            ),
            await client_b.post(
                "/api/v1/transactions/withdrawals",
                json={
                    "source_account_id": acc_a["id"],
                    "amount": "10.00",
                    "currency_code": "USD",
                    "category": "OTHER",
                },
                headers=_money_headers(csrf_b),
            ),
            await client_b.post(
                "/api/v1/transactions/transfers",
                json={
                    "source_account_id": acc_a["id"],
                    "destination_account_number": acc_b["account_number"],
                    "amount": "10.00",
                    "currency_code": "USD",
                    "category": "TRANSFER",
                },
                headers=_money_headers(csrf_b),
            ),
            await client_b.get("/api/v1/transactions", params={"account_id": acc_a["id"]}),
            await client_b.get(f"/api/v1/transactions/{dep_a['id']}"),
        ]

        for resp in attempts:
            assert resp.status_code == 404
            assert resp.json()["error"]["code"] == "RESOURCE_NOT_FOUND"

        # Verify AUTHZ_DENIED audit records were logged for Attacker B
        denials = list(
            (
                await app_db_session.execute(
                    select(AuditLog).where(
                        AuditLog.actor_id == UUID(user_b_id),
                        AuditLog.action == "AUTHZ_DENIED",
                        AuditLog.result == AuditResult.DENIED.value,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(denials) >= 7


async def test_daily_outgoing_and_simulated_deposit_limits_enforced(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _make_customer_client(test_session_factory, display_name="Limits User") as (
        client,
        _,
        csrf,
    ):
        acc = (
            await client.post(
                "/api/v1/accounts",
                json={"currency_code": "USD"},
                headers={CSRF_HEADER: csrf},
            )
        ).json()

        # Exceeding simulated_deposit_max_usd (5000.00) -> 422
        over_deposit = await client.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc["id"],
                "amount": "5000.01",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers=_money_headers(csrf),
        )
        assert over_deposit.status_code == 422
        assert over_deposit.json()["error"]["code"] == "LIMIT_EXCEEDED"

        # Seed 3000.00 USD in one valid deposit (< 5000.00), then exceed daily max (2000.00)
        seed = await client.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc["id"],
                "amount": "3000.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers=_money_headers(csrf),
        )
        assert seed.status_code == 201

        # 8 x 250.00 USD (= 2000.00, each <= 250 MFA step-up threshold), then 1.00 exceeds daily max
        for _ in range(8):
            ok_wd = await client.post(
                "/api/v1/transactions/withdrawals",
                json={
                    "source_account_id": acc["id"],
                    "amount": "250.00",
                    "currency_code": "USD",
                    "category": "OTHER",
                },
                headers=_money_headers(csrf),
            )
            assert ok_wd.status_code == 201

        over_daily = await client.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc["id"],
                "amount": "1.00",
                "currency_code": "USD",
                "category": "OTHER",
            },
            headers=_money_headers(csrf),
        )
        assert over_daily.status_code == 422
        assert over_daily.json()["error"]["code"] == "LIMIT_EXCEEDED"


async def test_naive_cursor_rejected_and_stale_in_flight_idempotency_reclaimed(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with _make_customer_client(test_session_factory, display_name="Cursor & Stale User") as (
        client,
        user_id,
        csrf,
    ):
        acc = (
            await client.post(
                "/api/v1/accounts",
                json={"currency_code": "THB"},
                headers={CSRF_HEADER: csrf},
            )
        ).json()

        # 1. Naive ISO timestamp cursor returns 400
        raw_cursor = json.dumps({"created_at": "2026-01-01T00:00:00", "id": str(uuid4())}).encode(
            "utf-8"
        )
        naive_cursor = base64.urlsafe_b64encode(raw_cursor).decode("ascii").rstrip("=")
        bad_cursor_resp = await client.get("/api/v1/transactions", params={"cursor": naive_cursor})
        assert bad_cursor_resp.status_code == 400
        assert bad_cursor_resp.json()["error"]["code"] == "INVALID_REQUEST"

        # 2. Stale IN_FLIGHT record (> 2 minutes old) is reclaimed on retry
        stale_key = uuid4()
        payload = {
            "destination_account_id": acc["id"],
            "amount": "250.00",
            "currency_code": "THB",
            "category": "SALARY",
        }
        req_hash = compute_request_hash("POST", "/api/v1/transactions/deposits", payload)
        app_db_session.add(
            IdempotencyKey(
                user_id=UUID(user_id),
                idempotency_key=stale_key,
                request_hash=req_hash,
                status=IdempotencyStatus.IN_FLIGHT.value,
                created_at=datetime.now(UTC) - timedelta(minutes=3),
                expires_at=datetime.now(UTC) + timedelta(hours=72),
            )
        )
        await app_db_session.commit()

        reclaimed = await client.post(
            "/api/v1/transactions/deposits",
            json=payload,
            headers=_money_headers(csrf, str(stale_key)),
        )
        assert reclaimed.status_code == 201
        assert reclaimed.json()["amount"] == "250.00"


async def test_list_transactions_currency_filter_includes_incoming_fx_transfers(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_customer_client(test_session_factory, display_name="FX Sender") as (
            sender,
            _,
            csrf_s,
        ),
        _make_customer_client(test_session_factory, display_name="FX Recipient") as (
            recipient,
            _,
            csrf_r,
        ),
    ):
        acc_usd = (
            await sender.post(
                "/api/v1/accounts",
                json={"currency_code": "USD"},
                headers={CSRF_HEADER: csrf_s},
            )
        ).json()
        acc_thb = (
            await recipient.post(
                "/api/v1/accounts",
                json={"currency_code": "THB"},
                headers={CSRF_HEADER: csrf_r},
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
            headers=_money_headers(csrf_s),
        )
        xfer = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_usd["id"],
                "destination_account_number": acc_thb["account_number"],
                "amount": "50.00",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers=_money_headers(csrf_s),
        )
        assert xfer.status_code == 201
        txn_id = xfer.json()["id"]

        listed = await recipient.get("/api/v1/transactions", params={"currency_code": "THB"})
        assert listed.status_code == 200
        assert any(item["id"] == txn_id for item in listed.json()["items"])
