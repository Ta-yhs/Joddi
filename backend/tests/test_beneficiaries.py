"""Integration & anti-IDOR tests for Saved Beneficiaries (favorites)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.main import create_app
from joddi.modules.identity.dependencies import CSRF_COOKIE, CSRF_HEADER


@asynccontextmanager
async def _make_customer(
    test_session_factory: async_sessionmaker[AsyncSession],
    *,
    display_name: str,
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
        email = f"ben-{uuid4().hex[:10]}@example.com"
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!2026",
                "display_name": display_name,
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


async def test_beneficiaries_crud_duplicate_closed_and_anti_idor(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _make_customer(test_session_factory, display_name="Alice Phom") as (client_a, _, csrf_a),
        _make_customer(test_session_factory, display_name="Bob Srisuk") as (client_b, _, csrf_b),
    ):
        acc_b_open = (
            await client_b.post(
                "/api/v1/accounts", json={"currency_code": "THB"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()
        acc_b_closed = (
            await client_b.post(
                "/api/v1/accounts", json={"currency_code": "USD"}, headers={CSRF_HEADER: csrf_b}
            )
        ).json()
        await client_b.post(
            f"/api/v1/accounts/{acc_b_closed['id']}/close", headers={CSRF_HEADER: csrf_b}
        )

        # Unknown account rejected (404)
        missing = await client_a.post(
            "/api/v1/beneficiaries",
            json={"account_number": "9999999999", "nickname": "Unknown"},
            headers={CSRF_HEADER: csrf_a},
        )
        assert missing.status_code == 404

        # Closed account rejected (409)
        closed_resp = await client_a.post(
            "/api/v1/beneficiaries",
            json={"account_number": acc_b_closed["account_number"], "nickname": "Closed"},
            headers={CSRF_HEADER: csrf_a},
        )
        assert closed_resp.status_code == 409

        # Save valid favorite
        created = await client_a.post(
            "/api/v1/beneficiaries",
            json={"account_number": acc_b_open["account_number"], "nickname": "Bob THB"},
            headers={CSRF_HEADER: csrf_a},
        )
        assert created.status_code == 201
        ben = created.json()
        assert ben["nickname"] == "Bob THB"
        assert ben["recipient_display_name"] == "Bob S."
        assert ben["currency_code"] == "THB"

        # Duplicate rejected (409 BENEFICIARY_ALREADY_EXISTS)
        dup = await client_a.post(
            "/api/v1/beneficiaries",
            json={"account_number": acc_b_open["account_number"], "nickname": "Bob Again"},
            headers={CSRF_HEADER: csrf_a},
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "BENEFICIARY_ALREADY_EXISTS"

        # List returns saved favorite
        listed = await client_a.get("/api/v1/beneficiaries")
        assert listed.status_code == 200
        assert len(listed.json()["items"]) == 1

        # Anti-IDOR: User B cannot rename or delete User A's beneficiary (404)
        idor_patch = await client_b.patch(
            f"/api/v1/beneficiaries/{ben['id']}",
            json={"nickname": "Hijack"},
            headers={CSRF_HEADER: csrf_b},
        )
        assert idor_patch.status_code == 404

        idor_del = await client_b.delete(
            f"/api/v1/beneficiaries/{ben['id']}",
            headers={CSRF_HEADER: csrf_b},
        )
        assert idor_del.status_code == 404

        # Owner updates & deletes cleanly
        renamed = await client_a.patch(
            f"/api/v1/beneficiaries/{ben['id']}",
            json={"nickname": "Bob Primary"},
            headers={CSRF_HEADER: csrf_a},
        )
        assert renamed.status_code == 200
        assert renamed.json()["nickname"] == "Bob Primary"

        deleted = await client_a.delete(
            f"/api/v1/beneficiaries/{ben['id']}",
            headers={CSRF_HEADER: csrf_a},
        )
        assert deleted.status_code == 204
        assert (await client_a.get("/api/v1/beneficiaries")).json()["items"] == []
