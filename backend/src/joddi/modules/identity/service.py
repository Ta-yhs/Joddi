"""Authentication, session rotation, lockout, and user profile business logic."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.config import get_settings
from joddi.core.email import EmailService
from joddi.core.enums import AuditResult, UserRole, UserStatus
from joddi.core.errors import AppError, ErrorCode
from joddi.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_password_async,
    hash_token,
    verify_password_async,
)
from joddi.modules.audit.service import AuditService
from joddi.modules.identity.models import AuthActionToken, RefreshToken, User
from joddi.modules.identity.schemas import LoginRequest, RegisterRequest, UpdateUserRequest

MAX_FAILED_LOGIN_ATTEMPTS = 5
LOCKOUT_DURATION = timedelta(minutes=15)

# Dummy Argon2id hash used to equalize timing when a login email does not exist
_DUMMY_PASSWORD_HASH = hash_password("dummy-timing-equalizer-password-2026")


@dataclass(frozen=True)
class AuthTokensResult:
    """Issued credentials returned by login and token refresh flows."""

    user: User
    access_token: str
    access_token_expires_in: int
    refresh_token: str
    csrf_token: str


class AuthService:
    """Domain service owning registration, login, token rotation, logout, and profile updates."""

    @staticmethod
    async def register(
        session: AsyncSession,
        data: RegisterRequest,
        *,
        request_id: UUID,
        source_ip: str | None,
    ) -> User:
        existing = await session.execute(select(User.id).where(User.email == str(data.email)))
        if existing.scalar_one_or_none() is not None:
            raise AppError(
                code=ErrorCode.EMAIL_ALREADY_EXISTS,
                message="An account with this email already exists.",
                status_code=status.HTTP_409_CONFLICT,
            )

        user = User(
            email=str(data.email),
            password_hash=await hash_password_async(data.password),
            display_name=data.display_name,
            role=UserRole.CUSTOMER.value,
            preferred_language=data.preferred_language.value,
            timezone=data.timezone,
            status=UserStatus.ACTIVE.value,
        )
        session.add(user)
        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise AppError(
                code=ErrorCode.EMAIL_ALREADY_EXISTS,
                message="An account with this email already exists.",
                status_code=status.HTTP_409_CONFLICT,
            ) from exc

        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="REGISTER",
            target_type="user",
            target_id=str(user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"preferred_language": user.preferred_language, "timezone": user.timezone},
        )
        raw_verify_token = await AuthService._create_action_token(
            session,
            user_id=user.id,
            purpose="EMAIL_VERIFICATION",
            ttl=timedelta(hours=get_settings().email_verification_ttl_hours),
        )
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="EMAIL_VERIFICATION_SENT",
            target_type="user",
            target_id=str(user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        await EmailService.send_verification_email(email=user.email, token=raw_verify_token)
        return user

    @staticmethod
    async def login(
        session: AsyncSession,
        data: LoginRequest,
        *,
        request_id: UUID,
        source_ip: str | None,
    ) -> AuthTokensResult:
        now = datetime.now(UTC)
        # Read without FOR UPDATE first so Argon2id CPU work never holds a DB row lock
        stmt = select(User).where(User.email == str(data.email))
        result = await session.execute(stmt)
        user_snapshot = result.scalar_one_or_none()

        if user_snapshot is None:
            # Equalize timing against Argon2id verification on existing users
            await session.rollback()
            await verify_password_async(data.password, _DUMMY_PASSWORD_HASH)
            await AuditService.log_event(
                session,
                actor_id=None,
                actor_role="ANONYMOUS",
                action="LOGIN",
                target_type="user",
                target_id="unknown",
                result=AuditResult.FAILURE,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "invalid_credentials"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_INVALID_CREDENTIALS,
                message="Invalid email or password.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if user_snapshot.status == UserStatus.SUSPENDED.value:
            await AuditService.log_event(
                session,
                actor_id=user_snapshot.id,
                actor_role=user_snapshot.role,
                action="LOGIN",
                target_type="user",
                target_id=str(user_snapshot.id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "user_suspended"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_USER_SUSPENDED,
                message="This account has been suspended.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if user_snapshot.locked_until is not None and user_snapshot.locked_until > now:
            await AuditService.log_event(
                session,
                actor_id=user_snapshot.id,
                actor_role=user_snapshot.role,
                action="LOGIN",
                target_type="user",
                target_id=str(user_snapshot.id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "reason": "account_locked",
                    "locked_until": user_snapshot.locked_until.isoformat(),
                },
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_ACCOUNT_LOCKED,
                message="Account is temporarily locked due to too many failed login attempts.",
                status_code=status.HTTP_403_FORBIDDEN,
                details={"locked_until": user_snapshot.locked_until.isoformat()},
            )

        target_user_id = user_snapshot.id
        target_pw_hash = user_snapshot.password_hash
        await session.rollback()
        password_ok = await verify_password_async(data.password, target_pw_hash)

        user = (
            await session.execute(select(User).where(User.id == target_user_id).with_for_update())
        ).scalar_one()

        if user.status == UserStatus.SUSPENDED.value:
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="LOGIN",
                target_type="user",
                target_id=str(user.id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "user_suspended"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_USER_SUSPENDED,
                message="This account has been suspended.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if user.locked_until is not None and user.locked_until > now:
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="LOGIN",
                target_type="user",
                target_id=str(user.id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "account_locked", "locked_until": user.locked_until.isoformat()},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_ACCOUNT_LOCKED,
                message="Account is temporarily locked due to too many failed login attempts.",
                status_code=status.HTTP_403_FORBIDDEN,
                details={"locked_until": user.locked_until.isoformat()},
            )

        # If a previous lockout window has expired, reset counter before checking
        if user.locked_until is not None and user.locked_until <= now:
            user.failed_login_attempts = 0
            user.locked_until = None

        if not password_ok:
            user.failed_login_attempts += 1
            locked = user.failed_login_attempts >= MAX_FAILED_LOGIN_ATTEMPTS
            if locked:
                user.locked_until = now + LOCKOUT_DURATION

            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="LOGIN",
                target_type="user",
                target_id=str(user.id),
                result=AuditResult.FAILURE,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "reason": "invalid_credentials",
                    "failed_attempts": user.failed_login_attempts,
                    "account_locked": locked,
                },
            )
            await session.commit()

            if locked and user.locked_until is not None:
                raise AppError(
                    code=ErrorCode.AUTH_ACCOUNT_LOCKED,
                    message="Account locked for 15 minutes after 5 failed login attempts.",
                    status_code=status.HTTP_403_FORBIDDEN,
                    details={"locked_until": user.locked_until.isoformat()},
                )

            raise AppError(
                code=ErrorCode.AUTH_INVALID_CREDENTIALS,
                message="Invalid email or password.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        # Password verified: reset lockout tracking and issue fresh token family
        user.failed_login_attempts = 0
        user.locked_until = None

        tokens = await AuthService._issue_token_pair(
            session,
            user=user,
            token_family_id=uuid4(),
            now=now,
        )
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="LOGIN",
            target_type="user",
            target_id=str(user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        return tokens

    @staticmethod
    async def refresh(
        session: AsyncSession,
        raw_refresh_token: str | None,
        *,
        request_id: UUID,
        source_ip: str | None,
    ) -> AuthTokensResult:
        if not raw_refresh_token:
            raise AppError(
                code=ErrorCode.AUTH_UNAUTHORIZED,
                message="Refresh token is missing.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        now = datetime.now(UTC)
        token_digest = hash_token(raw_refresh_token)
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_digest).with_for_update()
        result = await session.execute(stmt)
        stored = result.scalar_one_or_none()

        if stored is None:
            raise AppError(
                code=ErrorCode.AUTH_UNAUTHORIZED,
                message="Invalid refresh token.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        user_result = await session.execute(select(User).where(User.id == stored.user_id))
        user = user_result.scalar_one()

        # Reuse detection (FR-AUTH-003): any already-revoked or replaced token revokes whole family
        if stored.revoked_at is not None or stored.replaced_by_token_id is not None:
            await session.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.token_family_id == stored.token_family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="TOKEN_REUSE_DETECTED",
                target_type="token_family",
                target_id=str(stored.token_family_id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"revoked_family": True},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_TOKEN_REUSE_DETECTED,
                message="Refresh token reuse detected. All sessions in this family were revoked.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if stored.expires_at <= now:
            stored.revoked_at = now
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_UNAUTHORIZED,
                message="Refresh token has expired.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if user.status == UserStatus.SUSPENDED.value:
            await session.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.token_family_id == stored.token_family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_USER_SUSPENDED,
                message="This account has been suspended.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        # Rotate: create successor token in same family and mark current token replaced + revoked
        new_tokens, new_row = await AuthService._issue_token_pair_with_row(
            session,
            user=user,
            token_family_id=stored.token_family_id,
            now=now,
        )
        stored.revoked_at = now
        stored.replaced_by_token_id = new_row.id

        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="TOKEN_REFRESH",
            target_type="token_family",
            target_id=str(stored.token_family_id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        return new_tokens

    @staticmethod
    async def logout(
        session: AsyncSession,
        *,
        user: User | None,
        raw_refresh_token: str | None,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        now = datetime.now(UTC)
        revoked_scope = "all_user_sessions"
        resolved_user = user

        if raw_refresh_token:
            token_digest = hash_token(raw_refresh_token)
            stmt = select(RefreshToken).where(RefreshToken.token_hash == token_digest)
            if resolved_user is not None:
                stmt = stmt.where(RefreshToken.user_id == resolved_user.id)
            stored = (await session.execute(stmt)).scalar_one_or_none()
            if stored is not None:
                await session.execute(
                    update(RefreshToken)
                    .where(
                        RefreshToken.token_family_id == stored.token_family_id,
                        RefreshToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                )
                revoked_scope = f"family:{stored.token_family_id}"
                if resolved_user is None:
                    resolved_user = (
                        await session.execute(select(User).where(User.id == stored.user_id))
                    ).scalar_one_or_none()
            elif resolved_user is not None:
                await session.execute(
                    update(RefreshToken)
                    .where(
                        RefreshToken.user_id == resolved_user.id, RefreshToken.revoked_at.is_(None)
                    )
                    .values(revoked_at=now)
                )
        elif resolved_user is not None:
            await session.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == resolved_user.id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=now)
            )

        if resolved_user is None:
            return

        await AuditService.log_event(
            session,
            actor_id=resolved_user.id,
            actor_role=resolved_user.role,
            action="LOGOUT",
            target_type="user",
            target_id=str(resolved_user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"scope": revoked_scope},
        )
        await session.commit()

    @staticmethod
    async def update_profile(
        session: AsyncSession,
        *,
        user: User,
        data: UpdateUserRequest,
        request_id: UUID,
        source_ip: str | None,
    ) -> User:
        updated_fields: list[str] = []
        if data.display_name is not None:
            user.display_name = data.display_name
            updated_fields.append("display_name")
        if data.preferred_language is not None:
            user.preferred_language = data.preferred_language.value
            updated_fields.append("preferred_language")
        if data.timezone is not None:
            user.timezone = data.timezone
            updated_fields.append("timezone")

        if updated_fields:
            user.updated_at = datetime.now(UTC)
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="PROFILE_UPDATE",
                target_type="user",
                target_id=str(user.id),
                result=AuditResult.SUCCESS,
                request_id=request_id,
                source_ip=source_ip,
                details={"updated_fields": updated_fields},
            )
            await session.commit()
            await session.refresh(user)

        return user

    @staticmethod
    async def _issue_token_pair(
        session: AsyncSession,
        *,
        user: User,
        token_family_id: UUID,
        now: datetime,
    ) -> AuthTokensResult:
        tokens, _ = await AuthService._issue_token_pair_with_row(
            session, user=user, token_family_id=token_family_id, now=now
        )
        return tokens

    @staticmethod
    async def _issue_token_pair_with_row(
        session: AsyncSession,
        *,
        user: User,
        token_family_id: UUID,
        now: datetime,
    ) -> tuple[AuthTokensResult, RefreshToken]:
        settings = get_settings()
        access_token, expires_in = create_access_token(user_id=str(user.id), role=user.role)
        raw_refresh = generate_opaque_token(48)
        csrf_token = generate_opaque_token(32)

        refresh_row = RefreshToken(
            user_id=user.id,
            token_family_id=token_family_id,
            token_hash=hash_token(raw_refresh),
            expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        )
        session.add(refresh_row)
        await session.flush()

        return (
            AuthTokensResult(
                user=user,
                access_token=access_token,
                access_token_expires_in=expires_in,
                refresh_token=raw_refresh,
                csrf_token=csrf_token,
            ),
            refresh_row,
        )

    @staticmethod
    async def _create_action_token(
        session: AsyncSession,
        *,
        user_id: UUID,
        purpose: str,
        ttl: timedelta,
    ) -> str:
        now = datetime.now(UTC)
        await session.execute(
            update(AuthActionToken)
            .where(
                AuthActionToken.user_id == user_id,
                AuthActionToken.purpose == purpose,
                AuthActionToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        raw_token = generate_opaque_token(32)
        session.add(
            AuthActionToken(
                user_id=user_id,
                purpose=purpose,
                token_hash=hash_token(raw_token),
                expires_at=now + ttl,
            )
        )
        await session.flush()
        return raw_token

    @staticmethod
    async def verify_email(
        session: AsyncSession,
        *,
        raw_token: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> User:
        now = datetime.now(UTC)
        digest = hash_token(raw_token.strip())
        token_row = (
            await session.execute(
                select(AuthActionToken)
                .where(
                    AuthActionToken.token_hash == digest,
                    AuthActionToken.purpose == "EMAIL_VERIFICATION",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        if token_row is None or token_row.used_at is not None or token_row.expires_at <= now:
            raise AppError(
                code=ErrorCode.INVALID_ACTION_TOKEN,
                message="Email verification token is invalid or expired.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        user = (
            await session.execute(
                select(User).where(User.id == token_row.user_id).with_for_update()
            )
        ).scalar_one()

        if user.email_verified_at is None:
            user.email_verified_at = now
        token_row.used_at = now
        await session.execute(
            update(AuthActionToken)
            .where(
                AuthActionToken.user_id == user.id,
                AuthActionToken.purpose == "EMAIL_VERIFICATION",
                AuthActionToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="EMAIL_VERIFIED",
            target_type="user",
            target_id=str(user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        return user

    @staticmethod
    async def resend_verification(
        session: AsyncSession,
        *,
        email: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        user = (
            await session.execute(select(User).where(User.email == email).with_for_update())
        ).scalar_one_or_none()
        if (
            user is None
            or user.email_verified_at is not None
            or user.status != UserStatus.ACTIVE.value
        ):
            return

        raw_token = await AuthService._create_action_token(
            session,
            user_id=user.id,
            purpose="EMAIL_VERIFICATION",
            ttl=timedelta(hours=get_settings().email_verification_ttl_hours),
        )
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="EMAIL_VERIFICATION_RESENT",
            target_type="user",
            target_id=str(user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        await EmailService.send_verification_email(email=user.email, token=raw_token)

    @staticmethod
    async def forgot_password(
        session: AsyncSession,
        *,
        email: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        user = (
            await session.execute(select(User).where(User.email == email).with_for_update())
        ).scalar_one_or_none()
        if user is None or user.status != UserStatus.ACTIVE.value:
            return

        raw_token = await AuthService._create_action_token(
            session,
            user_id=user.id,
            purpose="PASSWORD_RESET",
            ttl=timedelta(minutes=get_settings().password_reset_ttl_minutes),
        )
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="PASSWORD_RESET_REQUESTED",
            target_type="user",
            target_id=str(user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        await EmailService.send_password_reset_email(email=user.email, token=raw_token)

    @staticmethod
    async def reset_password(
        session: AsyncSession,
        *,
        raw_token: str,
        new_password: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        now = datetime.now(UTC)
        digest = hash_token(raw_token.strip())
        token_row = (
            await session.execute(
                select(AuthActionToken)
                .where(
                    AuthActionToken.token_hash == digest,
                    AuthActionToken.purpose == "PASSWORD_RESET",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        if token_row is None or token_row.used_at is not None or token_row.expires_at <= now:
            raise AppError(
                code=ErrorCode.INVALID_ACTION_TOKEN,
                message="Password reset token is invalid or expired.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        user = (
            await session.execute(
                select(User).where(User.id == token_row.user_id).with_for_update()
            )
        ).scalar_one()

        user.password_hash = await hash_password_async(new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        user.updated_at = now
        token_row.used_at = now

        # Revoke all active refresh token families across devices after password reset
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="PASSWORD_RESET_COMPLETED",
            target_type="user",
            target_id=str(user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
