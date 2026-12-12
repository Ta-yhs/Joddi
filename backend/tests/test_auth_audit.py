"""Integration & security tests for Identity, Auth, CSRF, RBAC, Rate Limit, and Audit Logging."""

from __future__ import annotations

from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import Depends
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.config import Settings, get_settings
from joddi.core.database import get_db_session
from joddi.core.enums import AuditResult, UserRole, UserStatus
from joddi.core.security import hash_token
from joddi.main import create_app
from joddi.modules.audit.models import AuditLog
from joddi.modules.audit.service import redact_details
from joddi.modules.identity.dependencies import (
    ACCESS_TOKEN_COOKIE,
    CSRF_COOKIE,
    CSRF_HEADER,
    REFRESH_TOKEN_COOKIE,
    require_admin,
)
from joddi.modules.identity.models import RefreshToken, User


def _unique_email(prefix: str = "cust") -> str:
    return f"{prefix}-{uuid4().hex[:10]}@example.com"


async def _register_and_login(
    client: AsyncClient,
    *,
    email: str | None = None,
    password: str = "StrongPassword!2026",
    display_name: str = "Somchai Prasert",
    preferred_language: str = "th",
) -> tuple[str, str, str]:
    """Helper returning (user_id, email, csrf_token) with active auth cookies in client."""
    target_email = email or _unique_email()
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": target_email,
            "password": password,
            "display_name": display_name,
            "preferred_language": preferred_language,
            "timezone": "Asia/Vientiane",
        },
    )
    assert reg.status_code == 201
    user_id: str = reg.json()["user"]["id"]

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": target_email, "password": password},
    )
    assert login.status_code == 200
    csrf_token = client.cookies.get(CSRF_COOKIE)
    assert csrf_token is not None
    return user_id, target_email, csrf_token


# -----------------------------------------------------------------------------
# FR-AUTH-001: Registration, Argon2id Hashing, Duplicate Email, Validation
# -----------------------------------------------------------------------------
async def test_register_customer_success_and_audit_logged(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    email = _unique_email("reg")
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email.upper(),
            "password": "VerySecurePassword!2026",
            "display_name": "Nattapong S.",
            "preferred_language": "th",
            "timezone": "Asia/Bangkok",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["user"]["email"] == email.lower()
    assert body["user"]["role"] == "CUSTOMER"
    assert body["user"]["preferred_language"] == "th"
    assert body["user"]["timezone"] == "Asia/Bangkok"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]

    # Verify Argon2id stored in DB
    user_id = UUID(body["user"]["id"])
    db_user = (await app_db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    assert db_user.password_hash.startswith("$argon2id$")

    # Verify audit log recorded without password
    audit = (
        await app_db_session.execute(
            select(AuditLog).where(
                AuditLog.actor_id == user_id,
                AuditLog.action == "REGISTER",
            )
        )
    ).scalar_one()
    assert audit.result == AuditResult.SUCCESS.value
    assert "VerySecurePassword!2026" not in str(audit.details)

    # Duplicate email returns 409 EMAIL_ALREADY_EXISTS
    dup = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "AnotherSecurePassword!2026",
            "display_name": "Dup User",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"


async def test_register_rejects_short_password_and_invalid_timezone(client: AsyncClient) -> None:
    weak = await client.post(
        "/api/v1/auth/register",
        json={
            "email": _unique_email("weak"),
            "password": "short",
            "display_name": "Weak",
        },
    )
    assert weak.status_code == 422
    assert weak.json()["error"]["code"] == "VALIDATION_ERROR"

    bad_tz = await client.post(
        "/api/v1/auth/register",
        json={
            "email": _unique_email("tz"),
            "password": "StrongPassword!2026",
            "display_name": "Bad TZ",
            "timezone": "Mars/Olympus_Mons",
        },
    )
    assert bad_tz.status_code == 422
    assert bad_tz.json()["error"]["code"] == "VALIDATION_ERROR"


# -----------------------------------------------------------------------------
# FR-AUTH-002: Login, Cookie Attributes, 5-Attempt Lockout, Suspended User
# -----------------------------------------------------------------------------
async def test_login_sets_httponly_cookies_and_allows_profile_read(client: AsyncClient) -> None:
    email = _unique_email("login")
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword!2026",
            "display_name": "Suda K.",
        },
    )

    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!2026"},
    )
    assert resp.status_code == 200
    assert resp.json()["access_token_expires_in"] == 900

    set_cookies = resp.headers.get_list("set-cookie")
    access_cookie_hdr = next(c for c in set_cookies if c.startswith(f"{ACCESS_TOKEN_COOKIE}="))
    refresh_cookie_hdr = next(c for c in set_cookies if c.startswith(f"{REFRESH_TOKEN_COOKIE}="))
    csrf_cookie_hdr = next(c for c in set_cookies if c.startswith(f"{CSRF_COOKIE}="))

    assert "httponly" in access_cookie_hdr.lower()
    assert "httponly" in refresh_cookie_hdr.lower()
    assert "samesite=strict" in refresh_cookie_hdr.lower()
    assert "httponly" not in csrf_cookie_hdr.lower()

    me = await client.get("/api/v1/users/me")
    assert me.status_code == 200
    assert me.json()["email"] == email


async def test_login_locks_account_after_five_failed_attempts(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    email = _unique_email("lockout")
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword!2026",
            "display_name": "Lockout Test",
        },
    )
    user_id = UUID(reg.json()["user"]["id"])

    # Attempts 1..4 -> 401 AUTH_INVALID_CREDENTIALS
    for _ in range(4):
        bad = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongPassword!9999"},
        )
        assert bad.status_code == 401
        assert bad.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"

    # Attempt 5 -> 403 AUTH_ACCOUNT_LOCKED with locked_until
    fifth = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "WrongPassword!9999"},
    )
    assert fifth.status_code == 403
    assert fifth.json()["error"]["code"] == "AUTH_ACCOUNT_LOCKED"
    assert "locked_until" in fifth.json()["error"]["details"]

    # Even with the correct password, locked account is still rejected
    while_locked = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!2026"},
    )
    assert while_locked.status_code == 403
    assert while_locked.json()["error"]["code"] == "AUTH_ACCOUNT_LOCKED"

    db_user = (await app_db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    assert db_user.failed_login_attempts == 5
    assert db_user.locked_until is not None


async def test_suspended_user_cannot_login(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    email = _unique_email("suspended")
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword!2026",
            "display_name": "Suspended User",
        },
    )
    user_id = UUID(reg.json()["user"]["id"])

    await app_db_session.execute(
        update(User).where(User.id == user_id).values(status=UserStatus.SUSPENDED.value)
    )
    await app_db_session.commit()

    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!2026"},
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "AUTH_USER_SUSPENDED"


# -----------------------------------------------------------------------------
# FR-AUTH-003: Rotating Refresh Tokens & Token-Family Revocation on Reuse (AC-01)
# -----------------------------------------------------------------------------
async def test_refresh_rotation_and_token_reuse_revokes_entire_family(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    user_id_str, _, csrf_1 = await _register_and_login(client)
    user_id = UUID(user_id_str)

    refresh_token_1 = client.cookies.get(REFRESH_TOKEN_COOKIE)
    assert refresh_token_1 is not None

    # Legitimate refresh #1 rotates token
    rot1 = await client.post(
        "/api/v1/auth/refresh",
        headers={CSRF_HEADER: csrf_1},
    )
    assert rot1.status_code == 200
    assert rot1.json()["access_token_expires_in"] == 900

    refresh_token_2 = client.cookies.get(REFRESH_TOKEN_COOKIE)
    csrf_2 = client.cookies.get(CSRF_COOKIE)
    assert refresh_token_2 is not None and refresh_token_2 != refresh_token_1
    assert csrf_2 is not None

    # Verify old token row points to replacement and is revoked
    old_row = (
        await app_db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token_1))
        )
    ).scalar_one()
    new_row = (
        await app_db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token_2))
        )
    ).scalar_one()
    assert old_row.revoked_at is not None
    assert old_row.replaced_by_token_id == new_row.id
    assert old_row.token_family_id == new_row.token_family_id
    assert new_row.revoked_at is None
    new_row_id = new_row.id

    # ATTACK: Replay rotated refresh_token_1 -> 401 AUTH_TOKEN_REUSE_DETECTED + revoke family!
    client.cookies.set(REFRESH_TOKEN_COOKIE, refresh_token_1, path="/api/v1/auth")
    replay = await client.post(
        "/api/v1/auth/refresh",
        headers={CSRF_HEADER: csrf_2},
    )
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "AUTH_TOKEN_REUSE_DETECTED"

    # Confirm the valid refresh_token_2 in the same family was also revoked!
    app_db_session.expire_all()
    revoked_new_row = (
        await app_db_session.execute(select(RefreshToken).where(RefreshToken.id == new_row_id))
    ).scalar_one()
    assert revoked_new_row.revoked_at is not None

    # Confirm TOKEN_REUSE_DETECTED audit log recorded
    reuse_audit = (
        await app_db_session.execute(
            select(AuditLog).where(
                AuditLog.actor_id == user_id,
                AuditLog.action == "TOKEN_REUSE_DETECTED",
            )
        )
    ).scalar_one()
    assert reuse_audit.result == AuditResult.DENIED.value

    # Attempting to use refresh_token_2 now also fails
    client.cookies.set(REFRESH_TOKEN_COOKIE, refresh_token_2, path="/api/v1/auth")
    client.cookies.set(CSRF_COOKIE, csrf_2, path="/")
    retry_after_revoke = await client.post(
        "/api/v1/auth/refresh",
        headers={CSRF_HEADER: csrf_2},
    )
    assert retry_after_revoke.status_code == 401


# -----------------------------------------------------------------------------
# FR-AUTH-004: CSRF Protection, Profile Update & Logout
# -----------------------------------------------------------------------------
async def test_csrf_enforced_on_profile_update_and_logout_revokes_session(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    _, _, csrf_token = await _register_and_login(client)
    saved_refresh = client.cookies.get(REFRESH_TOKEN_COOKIE)
    assert saved_refresh is not None

    # PATCH /users/me without CSRF header -> 403 AUTH_FORBIDDEN
    no_csrf = await client.patch("/api/v1/users/me", json={"display_name": "Hacker"})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "AUTH_FORBIDDEN"

    # PATCH /users/me with valid CSRF header -> 200 OK
    ok_patch = await client.patch(
        "/api/v1/users/me",
        json={
            "display_name": "Somchai Updated",
            "preferred_language": "en",
            "timezone": "Asia/Bangkok",
        },
        headers={CSRF_HEADER: csrf_token},
    )
    assert ok_patch.status_code == 200
    assert ok_patch.json()["display_name"] == "Somchai Updated"
    assert ok_patch.json()["preferred_language"] == "en"
    assert ok_patch.json()["timezone"] == "Asia/Bangkok"

    # Logout without CSRF -> 403
    bad_logout = await client.post("/api/v1/auth/logout")
    assert bad_logout.status_code == 403

    # Logout with CSRF -> 204 and revokes refresh token in DB
    ok_logout = await client.post("/api/v1/auth/logout", headers={CSRF_HEADER: csrf_token})
    assert ok_logout.status_code == 204

    token_row = (
        await app_db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(saved_refresh))
        )
    ).scalar_one()
    assert token_row.revoked_at is not None


async def test_unauthenticated_access_denied_by_default(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/users/me")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "AUTH_UNAUTHORIZED"


# -----------------------------------------------------------------------------
# RBAC-1 & FR-AUD-001: Role Escalation Blocked & Audited
# -----------------------------------------------------------------------------
async def test_rbac_blocks_customer_from_admin_route_and_writes_audit_log(
    app_db_session: AsyncSession,
) -> None:
    app = create_app()

    async def _override_db() -> AsyncSession:  # type: ignore[misc]
        yield app_db_session

    app.dependency_overrides[get_db_session] = _override_db

    @app.get("/api/v1/test-admin-only")
    async def _admin_probe(_admin: User = Depends(require_admin)) -> dict[str, str]:
        return {"ok": "admin"}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        user_id_str, _, _ = await _register_and_login(test_client)
        user_id = UUID(user_id_str)

        denied = await test_client.get("/api/v1/test-admin-only")
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "AUTH_FORBIDDEN"

        audit = (
            await app_db_session.execute(
                select(AuditLog).where(
                    AuditLog.actor_id == user_id,
                    AuditLog.action == "AUTHZ_DENIED",
                )
            )
        ).scalar_one()
        assert audit.result == AuditResult.DENIED.value
        assert audit.actor_role == UserRole.CUSTOMER.value

        # Promote user to ADMIN and verify access succeeds
        await app_db_session.execute(
            update(User).where(User.id == user_id).values(role=UserRole.ADMIN.value)
        )
        await app_db_session.commit()

        allowed = await test_client.get("/api/v1/test-admin-only")
        assert allowed.status_code == 200
        assert allowed.json() == {"ok": "admin"}


# -----------------------------------------------------------------------------
# Rate Limiting & Audit Redaction Hygiene
# -----------------------------------------------------------------------------
async def test_login_rate_limit_enforced_with_headers(client: AsyncClient) -> None:
    email = _unique_email("ratelimit")
    # 10 requests allowed per minute -> 11th returns 429 with Retry-After
    for _ in range(10):
        r = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongPassword!2026"},
        )
        assert r.status_code == 401
        assert r.headers["X-RateLimit-Limit"] == "10"

    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "WrongPassword!2026"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert int(blocked.headers["Retry-After"]) >= 1
    assert blocked.headers["X-RateLimit-Remaining"] == "0"


def test_audit_redaction_strips_secrets_and_masks_account_numbers() -> None:
    raw = {
        "password": "SuperSecretPassword!123",
        "refresh_token": "opaque_raw_token",
        "csrf_token": "csrf_val",
        "account_number": "2004819207",
        "nested": {
            "api_key": "sk-deepseek-secret",
            "destination_account_number": "2009918274",
            "safe_note": "ok",
        },
    }
    redacted = redact_details(raw)
    assert redacted is not None
    assert redacted["password"] == "[REDACTED]"
    assert redacted["refresh_token"] == "[REDACTED]"
    assert redacted["csrf_token"] == "[REDACTED]"
    assert redacted["account_number"] == "****9207"
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert redacted["nested"]["destination_account_number"] == "****8274"
    assert redacted["nested"]["safe_note"] == "ok"


# -----------------------------------------------------------------------------
# FR-AUTH-004 Dual-Mode Auth: Mobile Bearer Token & Secure Rotation
# -----------------------------------------------------------------------------
async def test_mobile_dual_auth_login_bearer_refresh_reuse_and_logout(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    email = _unique_email("mobile")
    password = "MobileStrongPassword!2026"

    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": "Mobile Customer",
            "preferred_language": "th",
            "timezone": "Asia/Vientiane",
        },
    )
    assert reg.status_code == 201

    # 1. Web login MUST NOT expose raw tokens in JSON body
    web_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert web_login.status_code == 200
    assert "tokens" not in web_login.json()
    assert ACCESS_TOKEN_COOKIE in web_login.cookies

    # Clear cookies so mobile requests run cleanly without browser cookie state
    client.cookies.clear()

    # 2. Mobile login with X-Client-Type: mobile returns JSON token pair and sets NO cookies
    mob_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"X-Client-Type": "mobile"},
    )
    assert mob_login.status_code == 200
    body = mob_login.json()
    assert "tokens" in body
    assert body["tokens"]["token_type"] == "bearer"
    assert body["tokens"]["expires_in"] == body["access_token_expires_in"]
    assert ACCESS_TOKEN_COOKIE not in mob_login.cookies
    assert REFRESH_TOKEN_COOKIE not in mob_login.cookies

    access_1 = body["tokens"]["access_token"]
    refresh_1 = body["tokens"]["refresh_token"]

    # 3. Protected GET and mutating PATCH work with Authorization: Bearer and NO CSRF header
    me = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {access_1}"})
    assert me.status_code == 200
    assert me.json()["email"] == email

    patch_ok = await client.patch(
        "/api/v1/users/me",
        json={"display_name": "Mobile Updated"},
        headers={"Authorization": f"Bearer {access_1}"},
    )
    assert patch_ok.status_code == 200
    assert patch_ok.json()["display_name"] == "Mobile Updated"

    # 4. Mobile refresh rotates tokens using JSON body (no CSRF header required)
    mob_refresh = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_1},
        headers={"X-Client-Type": "mobile"},
    )
    assert mob_refresh.status_code == 200
    refreshed_body = mob_refresh.json()
    access_2 = refreshed_body["tokens"]["access_token"]
    refresh_2 = refreshed_body["tokens"]["refresh_token"]
    assert refresh_2 != refresh_1
    assert REFRESH_TOKEN_COOKIE not in mob_refresh.cookies

    me_after_refresh = await client.get(
        "/api/v1/users/me", headers={"Authorization": f"Bearer {access_2}"}
    )
    assert me_after_refresh.status_code == 200

    # 5. Reusing rotated mobile refresh_1 triggers 401 AUTH_TOKEN_REUSE_DETECTED and revokes family
    reused = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_1},
        headers={"X-Client-Type": "mobile"},
    )
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "AUTH_TOKEN_REUSE_DETECTED"

    # refresh_2 in the revoked family must now fail as well
    revoked_attempt = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_2},
        headers={"X-Client-Type": "mobile"},
    )
    assert revoked_attempt.status_code == 401

    # 6. Fresh mobile login -> logout revokes its refresh token family
    mob_login_2 = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"X-Client-Type": "mobile"},
    )
    assert mob_login_2.status_code == 200
    access_3 = mob_login_2.json()["tokens"]["access_token"]
    refresh_3 = mob_login_2.json()["tokens"]["refresh_token"]

    mob_logout = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": refresh_3},
        headers={"X-Client-Type": "mobile", "Authorization": f"Bearer {access_3}"},
    )
    assert mob_logout.status_code == 204

    token_row = (
        await app_db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_3))
        )
    ).scalar_one()
    assert token_row.revoked_at is not None


async def test_invalid_bearer_header_never_falls_back_to_cookies(
    client: AsyncClient,
) -> None:
    await _register_and_login(client)
    assert ACCESS_TOKEN_COOKIE in client.cookies

    # Sending a bogus Bearer token alongside valid cookies MUST fail 401 (prevents CSRF bypass)
    resp = await client.patch(
        "/api/v1/users/me",
        json={"display_name": "Should Fail"},
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "AUTH_UNAUTHORIZED"

    # Mobile refresh without JSON refresh_token MUST NOT read web refresh cookie
    bad_mob_refresh = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-Client-Type": "mobile"},
    )
    assert bad_mob_refresh.status_code == 401
    assert bad_mob_refresh.json()["error"]["code"] == "AUTH_UNAUTHORIZED"


async def test_expired_access_cookie_logout_still_revokes_refresh_family(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    user_id, _, csrf = await _register_and_login(client)
    refresh_raw = client.cookies.get(REFRESH_TOKEN_COOKIE)
    assert refresh_raw is not None

    settings = get_settings()
    expired_access = jwt.encode(
        {
            "sub": user_id,
            "role": UserRole.CUSTOMER.value,
            "iat": 1000,
            "exp": 1001,
            "jti": str(uuid4()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    client.cookies.set(ACCESS_TOKEN_COOKIE, expired_access)

    logout_resp = await client.post("/api/v1/auth/logout", headers={CSRF_HEADER: csrf})
    assert logout_resp.status_code == 204

    token_row = (
        await app_db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_raw))
        )
    ).scalar_one()
    assert token_row.revoked_at is not None


async def test_untrusted_x_forwarded_for_ignored_for_rate_limit_and_audit_ip(
    client: AsyncClient,
    app_db_session: AsyncSession,
) -> None:
    user_id, _, _ = await _register_and_login(client)
    audits = list(
        (
            await app_db_session.execute(
                select(AuditLog).where(
                    AuditLog.actor_id == UUID(user_id), AuditLog.action == "LOGIN"
                )
            )
        )
        .scalars()
        .all()
    )
    assert audits

    # _register_and_login already used 1 of the 10 allowed /auth/login attempts/min.
    # Rotating spoofed X-Forwarded-For from an untrusted peer cannot bypass login rate limit
    # nor record spoofed IP in audit_logs.
    for idx in range(9):
        await client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword!2026"},
            headers={"X-Forwarded-For": f"203.0.113.{idx + 1}"},
        )

    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "WrongPassword!2026"},
        headers={"X-Forwarded-For": "203.0.113.250"},
    )
    assert blocked.status_code == 429

    # Verify latest failed login audit log did not trust spoofed X-Forwarded-For IP
    latest_failed = (
        (
            await app_db_session.execute(
                select(AuditLog)
                .where(AuditLog.action == "LOGIN", AuditLog.result == AuditResult.FAILURE.value)
                .order_by(AuditLog.created_at.desc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )
    assert latest_failed
    assert all(not str(entry.source_ip or "").startswith("203.0.113.") for entry in latest_failed)


def test_production_settings_reject_placeholder_jwt_and_insecure_cookie() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            jwt_secret_key="dev-only-change-me-to-a-32-char-random-secret",
            cookie_secure=True,
        )

    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            jwt_secret_key="a-unique-production-secret-at-least-32-chars",
            cookie_secure=False,
        )

    ok_settings = Settings(
        app_env="production",
        jwt_secret_key="a-unique-production-secret-at-least-32-chars",
        cookie_secure=True,
    )
    assert ok_settings.app_env == "production"
