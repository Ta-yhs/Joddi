"""Integration & security tests for TOTP MFA enrollment, backup codes, and step-up gating."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.enums import AuditResult
from joddi.main import create_app
from joddi.modules.audit.models import AuditLog
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER
from joddi.modules.identity.mfa import TOTP_PERIOD_SECONDS, compute_totp_code
from joddi.modules.identity.models import User


@asynccontextmanager
async def _make_customer(
    test_session_factory: async_sessionmaker[AsyncSession],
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
        email = f"mfa-{uuid4().hex[:10]}@example.com"
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": "MFA Tester",
                "preferred_language": "en",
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
        csrf = client.cookies.get(CSRF_COOKIE)
        assert csrf is not None
        yield client, user_id, csrf


def _current_step() -> int:
    return int(time.time()) // TOTP_PERIOD_SECONDS


async def test_totp_enrollment_replay_protection_and_disable(
    test_session_factory: async_sessionmaker[AsyncSession],
    app_db_session: AsyncSession,
) -> None:
    async with _make_customer(test_session_factory) as (client, user_id_str, csrf):
        user_id = UUID(user_id_str)

        status_before = await client.get("/api/v1/auth/mfa/status")
        assert status_before.status_code == 200
        assert status_before.json()["totp_enabled"] is False
        assert status_before.json()["thresholds_by_currency"] == {
            "LAK": "5000000",
            "USD": "250.00",
            "THB": "8000.00",
        }

        setup = await client.post("/api/v1/auth/mfa/totp/setup", headers={CSRF_HEADER: csrf})
        assert setup.status_code == 200
        secret: str = setup.json()["secret"]
        assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")

        # Encrypted at rest in DB (not plaintext secret)
        db_user = (
            await app_db_session.execute(select(User).where(User.id == user_id))
        ).scalar_one()
        assert db_user.totp_secret_encrypted is not None
        assert secret not in db_user.totp_secret_encrypted
        assert db_user.totp_enabled is False

        # Wrong TOTP code rejected
        bad_verify = await client.post(
            "/api/v1/auth/mfa/totp/verify-setup",
            json={"code": "000000"},
            headers={CSRF_HEADER: csrf},
        )
        assert bad_verify.status_code == 401
        assert bad_verify.json()["error"]["code"] == "MFA_INVALID_CODE"

        # Valid TOTP code enables MFA and generates 8 backup codes
        step = _current_step()
        good_code = compute_totp_code(secret, step)
        verify = await client.post(
            "/api/v1/auth/mfa/totp/verify-setup",
            json={"code": good_code},
            headers={CSRF_HEADER: csrf},
        )
        assert verify.status_code == 200
        assert verify.json()["enabled"] is True
        backup_codes: list[str] = verify.json()["backup_codes"]
        assert len(backup_codes) == 8

        # Replay of the exact same TOTP code in the same 30s window is blocked
        replay_step_up = await client.post(
            "/api/v1/auth/mfa/step-up",
            json={
                "code": good_code,
                "action": "TRANSFER",
                "amount": "300.00",
                "currency_code": "USD",
            },
            headers={CSRF_HEADER: csrf},
        )
        assert replay_step_up.status_code == 401
        assert replay_step_up.json()["error"]["code"] == "MFA_INVALID_CODE"

        # Single-use backup code works for step-up, then cannot be reused
        backup_step_up = await client.post(
            "/api/v1/auth/mfa/step-up",
            json={
                "code": backup_codes[0],
                "action": "TRANSFER",
                "amount": "300.00",
                "currency_code": "USD",
            },
            headers={CSRF_HEADER: csrf},
        )
        assert backup_step_up.status_code == 200
        assert backup_step_up.json()["step_up_token"]

        reuse_backup = await client.post(
            "/api/v1/auth/mfa/step-up",
            json={
                "code": backup_codes[0],
                "action": "TRANSFER",
                "amount": "300.00",
                "currency_code": "USD",
            },
            headers={CSRF_HEADER: csrf},
        )
        assert reuse_backup.status_code == 401

        # Wrong password cannot disable MFA
        bad_disable = await client.post(
            "/api/v1/auth/mfa/totp/disable",
            json={"password": "WrongPassword!2026", "code": backup_codes[1]},
            headers={CSRF_HEADER: csrf},
        )
        assert bad_disable.status_code == 401

        # Valid password + unused backup code disables MFA cleanly
        good_disable = await client.post(
            "/api/v1/auth/mfa/totp/disable",
            json={"password": "StrongPassword!2026", "code": backup_codes[1]},
            headers={CSRF_HEADER: csrf},
        )
        assert good_disable.status_code == 204

        status_after = await client.get("/api/v1/auth/mfa/status")
        assert status_after.json()["totp_enabled"] is False
        assert status_after.json()["backup_codes_remaining"] == 0

        # Audit logs recorded without exposing raw secrets/codes
        logs = list(
            (
                await app_db_session.execute(
                    select(AuditLog).where(
                        AuditLog.actor_id == user_id,
                        AuditLog.action.like("MFA_%"),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert any(
            log.action == "MFA_TOTP_ENABLED" and log.result == AuditResult.SUCCESS.value
            for log in logs
        )
        assert any(
            log.action == "MFA_TOTP_DISABLED" and log.result == AuditResult.SUCCESS.value
            for log in logs
        )
        for log in logs:
            assert secret not in str(log.details)
            assert backup_codes[0] not in str(log.details)


async def test_step_up_thresholds_binding_and_idempotency_preservation(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_customer(test_session_factory) as (sender, _, csrf_s),
        _make_customer(test_session_factory) as (recipient, _, csrf_r),
    ):
        acc_s = (
            await sender.post(
                "/api/v1/accounts",
                json={"currency_code": "USD"},
                headers={CSRF_HEADER: csrf_s},
            )
        ).json()
        acc_r = (
            await recipient.post(
                "/api/v1/accounts",
                json={"currency_code": "USD"},
                headers={CSRF_HEADER: csrf_r},
            )
        ).json()

        dep = await sender.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc_s["id"],
                "amount": "2000.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers={CSRF_HEADER: csrf_s, "Idempotency-Key": str(uuid4())},
        )
        assert dep.status_code == 201

        # Exactly at threshold (250.00 USD) succeeds WITHOUT MFA enrollment
        at_threshold = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_s["id"],
                "destination_account_number": acc_r["account_number"],
                "amount": "250.00",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={CSRF_HEADER: csrf_s, "Idempotency-Key": str(uuid4())},
        )
        assert at_threshold.status_code == 201

        # Above threshold (250.01 USD) without MFA enrolled -> 403 MFA_ENROLLMENT_REQUIRED
        shared_idem = str(uuid4())
        above_unenrolled = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_s["id"],
                "destination_account_number": acc_r["account_number"],
                "amount": "250.01",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={CSRF_HEADER: csrf_s, "Idempotency-Key": shared_idem},
        )
        assert above_unenrolled.status_code == 403
        assert above_unenrolled.json()["error"]["code"] == "MFA_ENROLLMENT_REQUIRED"

        # Enroll TOTP (use step - 1 so current step stays available for step-up)
        setup = await sender.post("/api/v1/auth/mfa/totp/setup", headers={CSRF_HEADER: csrf_s})
        secret: str = setup.json()["secret"]
        step = _current_step()
        enable = await sender.post(
            "/api/v1/auth/mfa/totp/verify-setup",
            json={"code": compute_totp_code(secret, step - 1)},
            headers={CSRF_HEADER: csrf_s},
        )
        assert enable.status_code == 200

        # Above threshold with MFA enrolled, missing token -> 403 MFA_STEP_UP_REQUIRED
        # Reuses the SAME Idempotency-Key (never poisoned by earlier 403)
        above_no_token = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_s["id"],
                "destination_account_number": acc_r["account_number"],
                "amount": "250.01",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={CSRF_HEADER: csrf_s, "Idempotency-Key": shared_idem},
        )
        assert above_no_token.status_code == 403
        assert above_no_token.json()["error"]["code"] == "MFA_STEP_UP_REQUIRED"

        # Obtain step-up token bound to TRANSFER 250.01 USD
        step_up_resp = await sender.post(
            "/api/v1/auth/mfa/step-up",
            json={
                "code": compute_totp_code(secret, step),
                "action": "TRANSFER",
                "amount": "250.01",
                "currency_code": "USD",
            },
            headers={CSRF_HEADER: csrf_s},
        )
        assert step_up_resp.status_code == 200
        step_up_token: str = step_up_resp.json()["step_up_token"]

        # Token bound to TRANSFER 250.01 USD cannot authorize WITHDRAWAL 250.01 USD
        wrong_action = await sender.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc_s["id"],
                "amount": "250.01",
                "currency_code": "USD",
                "category": "OTHER",
            },
            headers={
                CSRF_HEADER: csrf_s,
                "Idempotency-Key": str(uuid4()),
                "X-Step-Up-Token": step_up_token,
            },
        )
        assert wrong_action.status_code == 403
        assert wrong_action.json()["error"]["code"] == "MFA_STEP_UP_REQUIRED"

        # Token bound to 250.01 USD cannot authorize 260.00 USD
        wrong_amount = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_s["id"],
                "destination_account_number": acc_r["account_number"],
                "amount": "260.00",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={
                CSRF_HEADER: csrf_s,
                "Idempotency-Key": str(uuid4()),
                "X-Step-Up-Token": step_up_token,
            },
        )
        assert wrong_amount.status_code == 403

        # Matching TRANSFER 250.01 USD with SAME Idempotency-Key succeeds
        ok_transfer = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_s["id"],
                "destination_account_number": acc_r["account_number"],
                "amount": "250.01",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={
                CSRF_HEADER: csrf_s,
                "Idempotency-Key": shared_idem,
                "X-Step-Up-Token": step_up_token,
            },
        )
        assert ok_transfer.status_code == 201
        txn_id = ok_transfer.json()["id"]

        # Replaying the completed Idempotency-Key WITHOUT a new step-up token returns cached 201
        replay = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_s["id"],
                "destination_account_number": acc_r["account_number"],
                "amount": "250.01",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={CSRF_HEADER: csrf_s, "Idempotency-Key": shared_idem},
        )
        assert replay.status_code == 201
        assert replay.headers.get("Idempotency-Replayed") == "true"
        assert replay.json()["id"] == txn_id

        # Reusing the consumed step-up token on a NEW transfer is rejected
        reuse_token = await sender.post(
            "/api/v1/transactions/transfers",
            json={
                "source_account_id": acc_s["id"],
                "destination_account_number": acc_r["account_number"],
                "amount": "250.01",
                "currency_code": "USD",
                "category": "TRANSFER",
            },
            headers={
                CSRF_HEADER: csrf_s,
                "Idempotency-Key": str(uuid4()),
                "X-Step-Up-Token": step_up_token,
            },
        )
        assert reuse_token.status_code == 403

        # High-value withdrawal using step + 1 works too
        wd_step_up = await sender.post(
            "/api/v1/auth/mfa/step-up",
            json={
                "code": compute_totp_code(secret, step + 1),
                "action": "WITHDRAWAL",
                "amount": "300.00",
                "currency_code": "USD",
            },
            headers={CSRF_HEADER: csrf_s},
        )
        assert wd_step_up.status_code == 200
        ok_wd = await sender.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc_s["id"],
                "amount": "300.00",
                "currency_code": "USD",
                "category": "OTHER",
            },
            headers={
                CSRF_HEADER: csrf_s,
                "Idempotency-Key": str(uuid4()),
                "X-Step-Up-Token": wd_step_up.json()["step_up_token"],
            },
        )
        assert ok_wd.status_code == 201


async def test_mfa_step_up_rate_limited_after_five_attempts(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _make_customer(test_session_factory) as (client, _, csrf):
        setup = await client.post("/api/v1/auth/mfa/totp/setup", headers={CSRF_HEADER: csrf})
        secret: str = setup.json()["secret"]
        step = _current_step()
        await client.post(
            "/api/v1/auth/mfa/totp/verify-setup",
            json={"code": compute_totp_code(secret, step - 1)},
            headers={CSRF_HEADER: csrf},
        )

        for _ in range(5):
            r = await client.post(
                "/api/v1/auth/mfa/step-up",
                json={
                    "code": "000000",
                    "action": "TRANSFER",
                    "amount": "300.00",
                    "currency_code": "USD",
                },
                headers={CSRF_HEADER: csrf},
            )
            assert r.status_code == 401

        blocked = await client.post(
            "/api/v1/auth/mfa/step-up",
            json={
                "code": "000000",
                "action": "TRANSFER",
                "amount": "300.00",
                "currency_code": "USD",
            },
            headers={CSRF_HEADER: csrf},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"


async def test_mfa_step_up_malformed_amount_returns_422_and_inline_mfa_is_rate_limited(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _make_customer(test_session_factory) as (client, _, csrf):
        acc = (
            await client.post(
                "/api/v1/accounts",
                json={"currency_code": "USD"},
                headers={CSRF_HEADER: csrf},
            )
        ).json()
        await client.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc["id"],
                "amount": "1000.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers={CSRF_HEADER: csrf, "Idempotency-Key": str(uuid4())},
        )

        setup = await client.post("/api/v1/auth/mfa/totp/setup", headers={CSRF_HEADER: csrf})
        secret: str = setup.json()["secret"]
        step = _current_step()
        await client.post(
            "/api/v1/auth/mfa/totp/verify-setup",
            json={"code": compute_totp_code(secret, step)},
            headers={CSRF_HEADER: csrf},
        )

        # Malformed amount in /mfa/step-up returns 422 cleanly (not 500)
        bad_amount = await client.post(
            "/api/v1/auth/mfa/step-up",
            json={
                "code": compute_totp_code(secret, step),
                "action": "TRANSFER",
                "amount": "not-a-number",
                "currency_code": "USD",
            },
            headers={CSRF_HEADER: csrf},
        )
        assert bad_amount.status_code == 422

        # Inline X-MFA-Code on withdrawals enforces strict 5/300s MFA limit
        for _ in range(5):
            r = await client.post(
                "/api/v1/transactions/withdrawals",
                json={
                    "source_account_id": acc["id"],
                    "amount": "300.00",
                    "currency_code": "USD",
                    "category": "OTHER",
                },
                headers={
                    CSRF_HEADER: csrf,
                    "Idempotency-Key": str(uuid4()),
                    "X-MFA-Code": "000000",
                },
            )
            assert r.status_code == 401

        rate_limited = await client.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc["id"],
                "amount": "300.00",
                "currency_code": "USD",
                "category": "OTHER",
            },
            headers={
                CSRF_HEADER: csrf,
                "Idempotency-Key": str(uuid4()),
                "X-MFA-Code": compute_totp_code(secret, step),
            },
        )
        assert rate_limited.status_code == 429
        assert rate_limited.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
