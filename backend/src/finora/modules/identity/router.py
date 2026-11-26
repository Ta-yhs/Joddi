"""FastAPI routers for /api/v1/auth and /api/v1/users endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Body, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from finora.core.config import get_settings
from finora.core.database import get_db_session
from finora.core.errors import AppError, ErrorBody, ErrorCode, ErrorEnvelope
from finora.core.rate_limit import rate_limit_dependency
from finora.modules.identity.dependencies import (
    ACCESS_TOKEN_COOKIE,
    CSRF_COOKIE,
    REFRESH_TOKEN_COOKIE,
    extract_bearer_token,
    get_client_ip,
    get_current_user,
    get_request_id,
    is_mobile_client,
    verify_csrf,
)
from finora.modules.identity.models import User
from finora.modules.identity.schemas import (
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    MobileTokenPair,
    RefreshRequest,
    RefreshResponse,
    RegisterRequest,
    RegisterResponse,
    UpdateUserRequest,
    UserResponse,
)
from finora.modules.identity.service import AuthService, AuthTokensResult

auth_router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])
users_router = APIRouter(prefix="/api/v1/users", tags=["Users"])


def _to_mobile_token_pair(tokens: AuthTokensResult) -> MobileTokenPair:
    return MobileTokenPair(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type="bearer",  # noqa: S106
        expires_in=tokens.access_token_expires_in,
    )


def _set_auth_cookies(response: Response, tokens: AuthTokensResult) -> None:
    settings = get_settings()
    refresh_max_age = settings.refresh_token_expire_days * 24 * 60 * 60

    response.set_cookie(
        key=ACCESS_TOKEN_COOKIE,
        value=tokens.access_token,
        max_age=tokens.access_token_expires_in,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/api/v1",
    )
    response.set_cookie(
        key=REFRESH_TOKEN_COOKIE,
        value=tokens.refresh_token,
        max_age=refresh_max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api/v1/auth",
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=tokens.csrf_token,
        max_age=refresh_max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=ACCESS_TOKEN_COOKIE,
        path="/api/v1",
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )
    response.delete_cookie(
        key=REFRESH_TOKEN_COOKIE,
        path="/api/v1/auth",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
    response.delete_cookie(
        key=CSRF_COOKIE,
        path="/",
        secure=settings.cookie_secure,
        httponly=False,
        samesite=settings.cookie_samesite,
    )


@auth_router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=RegisterResponse,
    operation_id="registerCustomer",
    dependencies=[Depends(rate_limit_dependency("auth:register", limit=10, window_seconds=60))],
)
async def register_customer(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> RegisterResponse:
    user = await AuthService.register(
        session,
        payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return RegisterResponse(user=UserResponse.model_validate(user))


@auth_router.post(
    "/login",
    status_code=status.HTTP_200_OK,
    response_model=LoginResponse,
    response_model_exclude_none=True,
    operation_id="loginUser",
    dependencies=[Depends(rate_limit_dependency("auth:login", limit=10, window_seconds=60))],
)
async def login_user(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> LoginResponse:
    tokens = await AuthService.login(
        session,
        payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    if is_mobile_client(request):
        return LoginResponse(
            user=UserResponse.model_validate(tokens.user),
            access_token_expires_in=tokens.access_token_expires_in,
            tokens=_to_mobile_token_pair(tokens),
        )

    _set_auth_cookies(response, tokens)
    return LoginResponse(
        user=UserResponse.model_validate(tokens.user),
        access_token_expires_in=tokens.access_token_expires_in,
    )


@auth_router.post(
    "/refresh",
    status_code=status.HTTP_200_OK,
    response_model=RefreshResponse,
    response_model_exclude_none=True,
    operation_id="refreshSession",
    dependencies=[
        Depends(rate_limit_dependency("auth:refresh", limit=30, window_seconds=60)),
    ],
)
async def refresh_session(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = Body(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> RefreshResponse | JSONResponse:
    mobile = is_mobile_client(request)
    if mobile:
        raw_refresh = payload.refresh_token if payload is not None else None
    else:
        await verify_csrf(request, session)
        raw_refresh = request.cookies.get(REFRESH_TOKEN_COOKIE)

    req_id = get_request_id(request)
    try:
        tokens = await AuthService.refresh(
            session,
            raw_refresh,
            request_id=req_id,
            source_ip=get_client_ip(request),
        )
    except AppError as exc:
        if exc.code == ErrorCode.AUTH_TOKEN_REUSE_DETECTED:
            envelope = ErrorEnvelope(
                error=ErrorBody(code=exc.code.value, message=exc.message, details=exc.details),
                request_id=str(req_id),
                timestamp=datetime.now(UTC),
            )
            err_response = JSONResponse(
                status_code=exc.status_code,
                content=envelope.model_dump(mode="json"),
            )
            if not mobile:
                _clear_auth_cookies(err_response)
            return err_response
        raise

    if mobile:
        return RefreshResponse(
            access_token_expires_in=tokens.access_token_expires_in,
            tokens=_to_mobile_token_pair(tokens),
        )

    _set_auth_cookies(response, tokens)
    return RefreshResponse(access_token_expires_in=tokens.access_token_expires_in)


@auth_router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="logoutUser",
    dependencies=[Depends(verify_csrf)],
)
async def logout_user(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = Body(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    use_mobile_mode = is_mobile_client(request) or extract_bearer_token(request) is not None
    raw_refresh = (
        (payload.refresh_token if payload is not None else None)
        if use_mobile_mode
        else request.cookies.get(REFRESH_TOKEN_COOKIE)
    )
    await AuthService.logout(
        session,
        user=current_user,
        raw_refresh_token=raw_refresh,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    if not use_mobile_mode:
        _clear_auth_cookies(response)


@users_router.get(
    "/me",
    status_code=status.HTTP_200_OK,
    response_model=UserResponse,
    operation_id="getCurrentUser",
)
async def get_current_user_profile(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    return UserResponse.model_validate(current_user)


@users_router.patch(
    "/me",
    status_code=status.HTTP_200_OK,
    response_model=UserResponse,
    operation_id="updateCurrentUser",
    dependencies=[Depends(verify_csrf)],
)
async def update_current_user_profile(
    payload: UpdateUserRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserResponse:
    updated = await AuthService.update_profile(
        session,
        user=current_user,
        data=payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return UserResponse.model_validate(updated)
