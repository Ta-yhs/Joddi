"""FastAPI dependencies for cookie JWT auth, Double-Submit CSRF, and RBAC (RBAC-1..3)."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID, uuid4

import jwt
from fastapi import Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.database import get_db_session
from joddi.core.enums import AuditResult, UserRole, UserStatus
from joddi.core.errors import AppError, ErrorCode
from joddi.core.rate_limit import extract_client_ip
from joddi.core.security import decode_access_token
from joddi.modules.audit.service import AuditService
from joddi.modules.identity.models import User

ACCESS_TOKEN_COOKIE = "joddi_access_token"  # noqa: S105
REFRESH_TOKEN_COOKIE = "joddi_refresh_token"  # noqa: S105
CSRF_COOKIE = "joddi_csrf"
CSRF_HEADER = "X-CSRF-Token"
CLIENT_TYPE_HEADER = "X-Client-Type"
MOBILE_CLIENT_TYPE = "mobile"


def is_mobile_client(request: Request) -> bool:
    """Return True when the caller opts into mobile Bearer token mode via X-Client-Type: mobile."""
    return request.headers.get(CLIENT_TYPE_HEADER, "").strip().lower() == MOBILE_CLIENT_TYPE


def extract_bearer_token(request: Request) -> str | None:
    """Extract Bearer JWT from Authorization header if present and non-empty."""
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def get_request_id(request: Request) -> UUID:
    """Extract UUID request_id populated by RequestIDMiddleware."""
    raw = getattr(request.state, "request_id", None)
    if isinstance(raw, str):
        try:
            return UUID(raw)
        except ValueError:
            pass
    return uuid4()


def get_client_ip(request: Request) -> str | None:
    """Return validated IP address string for PostgreSQL INET column, or None."""
    return extract_client_ip(request)


async def verify_csrf(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Enforce Double-Submit CSRF check on cookie-authenticated mutating requests (FR-AUTH-004).

    Requests carrying an Authorization: Bearer header are exempt because browsers never attach
    Authorization headers automatically across sites, and get_current_user strictly refuses to
    fall back to cookies whenever an Authorization header is present.
    """
    if extract_bearer_token(request) is not None:
        return

    cookie_token = request.cookies.get(CSRF_COOKIE)
    header_token = request.headers.get(CSRF_HEADER)

    if (
        not cookie_token
        or not header_token
        or not secrets.compare_digest(cookie_token, header_token)
    ):
        await AuditService.log_event(
            session,
            actor_id=None,
            actor_role="UNKNOWN",
            action="CSRF_VALIDATION_FAILED",
            target_type="http_request",
            target_id=request.url.path,
            result=AuditResult.DENIED,
            request_id=get_request_id(request),
            source_ip=get_client_ip(request),
            details={"method": request.method, "path": request.url.path},
        )
        await session.commit()
        raise AppError(
            code=ErrorCode.AUTH_FORBIDDEN,
            message="CSRF token is missing or invalid.",
            status_code=status.HTTP_403_FORBIDDEN,
        )


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """Validate Bearer JWT or httpOnly JWT cookie and load active User (RBAC-1)."""
    auth_header = request.headers.get("Authorization")
    if auth_header is not None:
        raw_token = extract_bearer_token(request)
        if not raw_token:
            raise AppError(
                code=ErrorCode.AUTH_UNAUTHORIZED,
                message="Invalid Authorization header format.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
    else:
        raw_token = request.cookies.get(ACCESS_TOKEN_COOKIE)

    if not raw_token:
        raise AppError(
            code=ErrorCode.AUTH_UNAUTHORIZED,
            message="Authentication credentials were not provided.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        claims = decode_access_token(raw_token)
        user_id = UUID(str(claims["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise AppError(
            code=ErrorCode.AUTH_UNAUTHORIZED,
            message="Invalid or expired access token.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(
            code=ErrorCode.AUTH_UNAUTHORIZED,
            message="User session is no longer valid.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    if user.status != UserStatus.ACTIVE.value:
        raise AppError(
            code=ErrorCode.AUTH_USER_SUSPENDED,
            message="This account has been suspended.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    return user


async def get_optional_current_user(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> User | None:
    """Best-effort user resolution for logout when the short-lived access JWT has expired."""
    auth_header = request.headers.get("Authorization")
    raw_token = (
        extract_bearer_token(request)
        if auth_header is not None
        else request.cookies.get(ACCESS_TOKEN_COOKIE)
    )
    if not raw_token:
        return None

    try:
        claims = decode_access_token(raw_token)
        user_id = UUID(str(claims["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        return None

    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


def require_role(
    *allowed_roles: UserRole,
) -> Callable[..., Coroutine[Any, Any, User]]:
    """Dependency factory enforcing RBAC role membership and auditing denials (RBAC-1)."""
    allowed_values = {r.value for r in allowed_roles}

    async def _role_guard(
        request: Request,
        current_user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_db_session),
    ) -> User:
        if current_user.role not in allowed_values:
            await AuditService.log_event(
                session,
                actor_id=current_user.id,
                actor_role=current_user.role,
                action="AUTHZ_DENIED",
                target_type="endpoint",
                target_id=f"{request.method} {request.url.path}",
                result=AuditResult.DENIED,
                request_id=get_request_id(request),
                source_ip=get_client_ip(request),
                details={
                    "required_roles": sorted(allowed_values),
                    "method": request.method,
                    "path": request.url.path,
                },
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_FORBIDDEN,
                message="You do not have permission to perform this action.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return current_user

    return _role_guard


require_customer = require_role(UserRole.CUSTOMER)
require_admin = require_role(UserRole.ADMIN)
