"""FastAPI routers for /api/v1/auth and /api/v1/users endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Body, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.config import get_settings
from joddi.core.database import get_db_session
from joddi.core.errors import AppError, ErrorBody, ErrorCode, ErrorEnvelope
from joddi.core.rate_limit import enforce_rate_limit, rate_limit_dependency
from joddi.modules.identity.dependencies import (
    ACCESS_TOKEN_COOKIE,
    CSRF_COOKIE,
    REFRESH_TOKEN_COOKIE,
    extract_bearer_token,
    get_client_ip,
    get_current_user,
    get_optional_current_user,
    get_request_id,
    is_mobile_client,
    verify_csrf,
)
from joddi.modules.identity.mfa import MfaService
from joddi.modules.identity.models import User
from joddi.modules.identity.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    MessageResponse,
    MfaStatusResponse,
    MfaStepUpRequest,
    MfaStepUpResponse,
    MfaTotpDisableRequest,
    MfaTotpSetupResponse,
    MfaTotpVerifyRequest,
    MfaTotpVerifyResponse,
    MobileTokenPair,
    RefreshRequest,
    RefreshResponse,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    UpdateUserRequest,
    UserResponse,
    VerifyEmailRequest,
    VerifyEmailResponse,
)
from joddi.modules.identity.service import AuthService, AuthTokensResult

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
)
async def logout_user(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = Body(default=None),
    current_user: User | None = Depends(get_optional_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    use_mobile_mode = is_mobile_client(request) or extract_bearer_token(request) is not None
    if not use_mobile_mode:
        await verify_csrf(request, session)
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


@auth_router.get(
    "/mfa/status",
    status_code=status.HTTP_200_OK,
    response_model=MfaStatusResponse,
    operation_id="getMfaStatus",
)
async def get_mfa_status(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MfaStatusResponse:
    data = await MfaService.get_status(session, user=current_user)
    return MfaStatusResponse.model_validate(data)


@auth_router.post(
    "/mfa/totp/setup",
    status_code=status.HTTP_200_OK,
    response_model=MfaTotpSetupResponse,
    operation_id="setupTotpMfa",
    dependencies=[Depends(verify_csrf)],
)
async def setup_totp_mfa(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MfaTotpSetupResponse:
    data = await MfaService.setup_totp(
        session,
        user=current_user,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return MfaTotpSetupResponse(**data)


@auth_router.post(
    "/mfa/totp/verify-setup",
    status_code=status.HTTP_200_OK,
    response_model=MfaTotpVerifyResponse,
    operation_id="verifyTotpMfaSetup",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("auth:mfa:verify-setup", limit=5, window_seconds=300)),
    ],
)
async def verify_totp_mfa_setup(
    payload: MfaTotpVerifyRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MfaTotpVerifyResponse:
    await enforce_rate_limit(
        request,
        response,
        scope="auth:mfa:verify-setup:user",
        subject=str(current_user.id),
        limit=5,
        window_seconds=300,
    )
    backup_codes = await MfaService.verify_totp_setup(
        session,
        user=current_user,
        code=payload.code,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return MfaTotpVerifyResponse(enabled=True, backup_codes=backup_codes)


@auth_router.post(
    "/mfa/totp/disable",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="disableTotpMfa",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("auth:mfa:disable", limit=5, window_seconds=300)),
    ],
)
async def disable_totp_mfa(
    payload: MfaTotpDisableRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await enforce_rate_limit(
        request,
        response,
        scope="auth:mfa:disable:user",
        subject=str(current_user.id),
        limit=5,
        window_seconds=300,
    )
    await MfaService.disable_totp(
        session,
        user=current_user,
        password=payload.password,
        code=payload.code,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )


@auth_router.post(
    "/mfa/step-up",
    status_code=status.HTTP_200_OK,
    response_model=MfaStepUpResponse,
    operation_id="verifyMfaStepUp",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("auth:mfa:step-up", limit=5, window_seconds=300)),
    ],
)
async def verify_mfa_step_up(
    payload: MfaStepUpRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MfaStepUpResponse:
    await enforce_rate_limit(
        request,
        response,
        scope="auth:mfa:step-up:user",
        subject=str(current_user.id),
        limit=5,
        window_seconds=300,
    )
    token, expires_in = await MfaService.create_step_up_token(
        session,
        user=current_user,
        code=payload.code,
        action=payload.action,
        amount_str=payload.amount,
        currency_code=payload.currency_code,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return MfaStepUpResponse(step_up_token=token, expires_in=expires_in)


@auth_router.post(
    "/verify-email",
    status_code=status.HTTP_200_OK,
    response_model=VerifyEmailResponse,
    operation_id="verifyEmail",
    dependencies=[Depends(rate_limit_dependency("auth:verify-email", limit=10, window_seconds=60))],
)
async def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> VerifyEmailResponse:
    user = await AuthService.verify_email(
        session,
        raw_token=payload.token,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return VerifyEmailResponse(verified=True, email=user.email)


@auth_router.post(
    "/resend-verification",
    status_code=status.HTTP_200_OK,
    response_model=MessageResponse,
    operation_id="resendVerificationEmail",
    dependencies=[
        Depends(rate_limit_dependency("auth:resend-verify", limit=3, window_seconds=900))
    ],
)
async def resend_verification_email(
    payload: ResendVerificationRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await AuthService.resend_verification(
        session,
        email=payload.email,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return MessageResponse(
        message="If an unverified account exists for this email, a verification link has been sent."
    )


@auth_router.post(
    "/forgot-password",
    status_code=status.HTTP_200_OK,
    response_model=MessageResponse,
    operation_id="forgotPassword",
    dependencies=[
        Depends(rate_limit_dependency("auth:forgot-password", limit=5, window_seconds=900))
    ],
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await AuthService.forgot_password(
        session,
        email=payload.email,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return MessageResponse(
        message="If an account exists for this email, a password reset link has been sent."
    )


@auth_router.post(
    "/reset-password",
    status_code=status.HTTP_200_OK,
    response_model=MessageResponse,
    operation_id="resetPassword",
    dependencies=[
        Depends(rate_limit_dependency("auth:reset-password", limit=5, window_seconds=900))
    ],
)
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await AuthService.reset_password(
        session,
        raw_token=payload.token,
        new_password=payload.new_password,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return MessageResponse(
        message="Password has been reset. Please sign in with your new password."
    )
