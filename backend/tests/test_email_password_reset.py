"""Integration & security tests for Email Verification and Forgot/Reset Password flows."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from httpx import AsyncClient
from pytest import MonkeyPatch
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.config import get_settings
from joddi.core.email import clear_test_email_outbox, get_test_email_outbox
from joddi.core.enums import AuditResult
from joddi.core.security import hash_token
from joddi.modules.audit.models import AuditLog
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER
from joddi.modules.identity.models import AuthActionToken, User


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:10]}@example.com"


async def test_signup_email_verification_resend_and_token_reuse_blocked(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    email = _email("verify")
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword!2026",
            "display_name": "Verify User",
            "preferred_language": "en",
            "timezone": "Asia/Vientiane",
        },
    )
    assert reg.status_code == 201
    user_data = reg.json()["user"]
    user_id = UUID(user_data["id"])
    assert user_data["email_verified"] is False
    assert user_data["email_verified_at"] is None

    outbox = get_test_email_outbox()
    assert len(outbox) == 1
    first_token = outbox[0].token
    assert outbox[0].purpose == "EMAIL_VERIFICATION"

    # Raw token must NOT be stored plaintext in DB
    token_rows = list(
        (
            await app_db_session.execute(
                select(AuthActionToken).where(AuthActionToken.user_id == user_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(token_rows) == 1
    assert token_rows[0].token_hash == hash_token(first_token)
    assert token_rows[0].token_hash != first_token

    # Anti-enumeration on unknown email resend
    unknown_resend = await client.post(
        "/api/v1/auth/resend-verification",
        json={"email": "nobody-unknown@example.com"},
    )
    assert unknown_resend.status_code == 200
    assert len(get_test_email_outbox()) == 1

    # Resend invalidates first token and issues a fresh token
    resend = await client.post("/api/v1/auth/resend-verification", json={"email": email})
    assert resend.status_code == 200
    assert len(get_test_email_outbox()) == 2
    second_token = get_test_email_outbox()[1].token
    assert second_token != first_token

    old_verify = await client.post("/api/v1/auth/verify-email", json={"token": first_token})
    assert old_verify.status_code == 400
    assert old_verify.json()["error"]["code"] == "INVALID_ACTION_TOKEN"

    good_verify = await client.post("/api/v1/auth/verify-email", json={"token": second_token})
    assert good_verify.status_code == 200
    assert good_verify.json() == {"verified": True, "email": email}

    # Single-use: verifying again fails
    reuse_verify = await client.post("/api/v1/auth/verify-email", json={"token": second_token})
    assert reuse_verify.status_code == 400

    # Login shows email_verified=True
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!2026"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["email_verified"] is True
    assert login.json()["user"]["email_verified_at"] is not None


async def test_email_verification_gate_blocks_unverified_outgoing_transfers_when_enforced(
    client: AsyncClient,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "true")
    get_settings.cache_clear()
    try:
        email = _email("gate")
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": "Gated User",
            },
        )
        verify_token = get_test_email_outbox()[-1].token

        await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "StrongPassword!2026"},
        )
        csrf = client.cookies.get(CSRF_COOKIE)
        assert csrf is not None

        acc = (
            await client.post(
                "/api/v1/accounts",
                json={"currency_code": "USD"},
                headers={CSRF_HEADER: csrf},
            )
        ).json()
        dep = await client.post(
            "/api/v1/transactions/deposits",
            json={
                "destination_account_id": acc["id"],
                "amount": "100.00",
                "currency_code": "USD",
                "category": "SALARY",
            },
            headers={CSRF_HEADER: csrf, "Idempotency-Key": str(uuid4())},
        )
        assert dep.status_code == 201

        idem = str(uuid4())
        blocked = await client.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc["id"],
                "amount": "25.00",
                "currency_code": "USD",
                "category": "FOOD",
            },
            headers={CSRF_HEADER: csrf, "Idempotency-Key": idem},
        )
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"

        # Verify email, then retry with the EXACT same Idempotency-Key -> succeeds
        v = await client.post("/api/v1/auth/verify-email", json={"token": verify_token})
        assert v.status_code == 200

        allowed = await client.post(
            "/api/v1/transactions/withdrawals",
            json={
                "source_account_id": acc["id"],
                "amount": "25.00",
                "currency_code": "USD",
                "category": "FOOD",
            },
            headers={CSRF_HEADER: csrf, "Idempotency-Key": idem},
        )
        assert allowed.status_code == 201
    finally:
        monkeypatch.delenv("REQUIRE_EMAIL_VERIFICATION", raising=False)
        get_settings.cache_clear()


async def test_forgot_and_reset_password_revokes_refresh_tokens_and_audits(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    email = _email("reset")
    old_pw = "OldStrongPassword!2026"
    new_pw = "NewStrongPassword!2026"

    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": old_pw,
            "display_name": "Reset User",
        },
    )
    assert reg.status_code == 201
    user_id = UUID(reg.json()["user"]["id"])

    # Mobile login to obtain refresh token before password reset
    mobile_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": old_pw},
        headers={"X-Client-Type": "mobile"},
    )
    assert mobile_login.status_code == 200
    pre_reset_refresh = mobile_login.json()["tokens"]["refresh_token"]

    clear_test_email_outbox()

    # Unknown email returns generic 200 without dispatching email
    unknown_forgot = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "no-such-user@example.com"},
    )
    assert unknown_forgot.status_code == 200
    assert len(get_test_email_outbox()) == 0

    # Valid email dispatches PASSWORD_RESET email
    forgot = await client.post("/api/v1/auth/forgot-password", json={"email": email})
    assert forgot.status_code == 200
    outbox = get_test_email_outbox()
    assert len(outbox) == 1
    assert outbox[0].purpose == "PASSWORD_RESET"
    reset_token = outbox[0].token

    # Short password rejected (422) and token remains unused
    weak_reset = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": "short"},
    )
    assert weak_reset.status_code == 422

    # Valid reset succeeds, revokes all active refresh tokens, unlocks account
    good_reset = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": new_pw},
    )
    assert good_reset.status_code == 200

    # Reusing reset token fails
    reuse_reset = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": new_pw},
    )
    assert reuse_reset.status_code == 400
    assert reuse_reset.json()["error"]["code"] == "INVALID_ACTION_TOKEN"

    # Pre-reset refresh token is now revoked
    stale_refresh = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": pre_reset_refresh},
        headers={"X-Client-Type": "mobile"},
    )
    assert stale_refresh.status_code == 401

    # Old password fails, new password succeeds
    old_login = await client.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
    assert old_login.status_code == 401
    new_login = await client.post("/api/v1/auth/login", json={"email": email, "password": new_pw})
    assert new_login.status_code == 200

    # Expired token rejected
    await client.post("/api/v1/auth/forgot-password", json={"email": email})
    exp_token = get_test_email_outbox()[-1].token
    await app_db_session.execute(
        update(AuthActionToken)
        .where(AuthActionToken.token_hash == hash_token(exp_token))
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await app_db_session.commit()
    expired_resp = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": exp_token, "new_password": new_pw},
    )
    assert expired_resp.status_code == 400

    # Verify audit logs recorded cleanly without exposing secrets/tokens
    logs = list(
        (
            await app_db_session.execute(
                select(AuditLog).where(
                    AuditLog.actor_id == user_id,
                    AuditLog.action.in_(["PASSWORD_RESET_REQUESTED", "PASSWORD_RESET_COMPLETED"]),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(logs) >= 2
    assert all(log.result == AuditResult.SUCCESS.value for log in logs)
    for log in logs:
        assert reset_token not in str(log.details)
        assert new_pw not in str(log.details)
        assert isinstance(log.actor_id, UUID)
        assert (
            await app_db_session.execute(select(User.id).where(User.id == user_id))
        ).scalar_one()


async def test_forgot_password_rate_limited(client: AsyncClient) -> None:
    for _ in range(5):
        r = await client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "nobody@example.com"},
        )
        assert r.status_code == 200

    blocked = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "nobody@example.com"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
