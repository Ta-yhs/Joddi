"""RFC 6238 TOTP MFA enrollment, backup codes, and step-up authorization service."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.config import Settings, get_settings
from joddi.core.enums import AuditResult, CurrencyCode
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import format_monetary_amount, parse_monetary_amount
from joddi.core.security import generate_opaque_token, hash_token, verify_password_async
from joddi.modules.audit.service import AuditService
from joddi.modules.identity.models import MfaStepUpToken, User, UserMfaBackupCode

TOTP_PERIOD_SECONDS = 30
TOTP_DIGITS = 6
TOTP_SKEW_STEPS = 1
BACKUP_CODE_COUNT = 8

StepUpAction = Literal["TRANSFER", "WITHDRAWAL", "SCHEDULED_TRANSFER"]


def _get_fernet(settings: Settings | None = None) -> Fernet:
    cfg = settings or get_settings()
    raw_key = cfg.mfa_encryption_key.strip()
    if raw_key:
        return Fernet(raw_key.encode("utf-8"))
    derived = hashlib.sha256(f"joddi-mfa-v1:{cfg.jwt_secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt_totp_secret(secret_b32: str, settings: Settings | None = None) -> str:
    return _get_fernet(settings).encrypt(secret_b32.encode("utf-8")).decode("utf-8")


def decrypt_totp_secret(token: str, settings: Settings | None = None) -> str:
    try:
        return _get_fernet(settings).decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise AppError(
            code=ErrorCode.INTERNAL_SERVER_ERROR,
            message="Failed to decrypt stored MFA secret.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        ) from exc


def generate_totp_secret() -> str:
    """Generate a 160-bit base32 secret without padding."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def compute_totp_code(secret_b32: str, counter: int) -> str:
    """Compute a 6-digit RFC 6238 TOTP code for the given counter step."""
    padded = secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{binary % (10**TOTP_DIGITS):0{TOTP_DIGITS}d}"


def verify_totp_code(
    secret_b32: str,
    code: str,
    *,
    now: datetime | None = None,
    last_used_step: int | None = None,
    window: int = TOTP_SKEW_STEPS,
) -> int | None:
    """Return the matched time step if valid and strictly newer than last_used_step."""
    cleaned = code.strip()
    if len(cleaned) != TOTP_DIGITS or not cleaned.isdigit():
        return None
    ts = int((now or datetime.now(UTC)).timestamp())
    current_step = ts // TOTP_PERIOD_SECONDS
    for delta in range(-window, window + 1):
        candidate_step = current_step + delta
        if last_used_step is not None and candidate_step <= last_used_step:
            continue
        expected = compute_totp_code(secret_b32, candidate_step)
        if secrets.compare_digest(expected, cleaned):
            return candidate_step
    return None


def build_otpauth_uri(secret_b32: str, email: str, issuer: str = "Joddi Lite") -> str:
    label = quote(f"{issuer}:{email}")
    issuer_param = quote(issuer)
    return (
        f"otpauth://totp/{label}?secret={secret_b32}"
        f"&issuer={issuer_param}&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD_SECONDS}"
    )


def _generate_backup_codes(count: int = BACKUP_CODE_COUNT) -> list[str]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes: list[str] = []
    for _ in range(count):
        part_a = "".join(secrets.choice(alphabet) for _ in range(4))
        part_b = "".join(secrets.choice(alphabet) for _ in range(4))
        codes.append(f"{part_a}-{part_b}")
    return codes


def _normalize_backup_code(raw: str) -> str:
    return raw.strip().upper().replace("-", "").replace(" ", "")


def get_step_up_threshold(currency: CurrencyCode, settings: Settings | None = None) -> Decimal:
    cfg = settings or get_settings()
    if currency == CurrencyCode.LAK:
        return cfg.mfa_step_up_threshold_lak
    if currency == CurrencyCode.USD:
        return cfg.mfa_step_up_threshold_usd
    return cfg.mfa_step_up_threshold_thb


def get_thresholds_map(settings: Settings | None = None) -> dict[str, str]:
    cfg = settings or get_settings()
    return {
        ccy.value: format_monetary_amount(get_step_up_threshold(ccy, cfg), ccy)
        for ccy in CurrencyCode
    }


class MfaService:
    """Owns TOTP enrollment, backup code recovery, and step-up verification."""

    @staticmethod
    async def get_status(session: AsyncSession, *, user: User) -> dict[str, object]:
        settings = get_settings()
        remaining = (
            await session.execute(
                select(func.count(UserMfaBackupCode.id)).where(
                    UserMfaBackupCode.user_id == user.id,
                    UserMfaBackupCode.used_at.is_(None),
                )
            )
        ).scalar_one()
        return {
            "totp_enabled": bool(user.totp_enabled),
            "totp_verified_at": user.totp_verified_at,
            "backup_codes_remaining": int(remaining or 0),
            "step_up_enabled": settings.mfa_step_up_enabled,
            "thresholds_by_currency": get_thresholds_map(settings),
        }

    @staticmethod
    async def setup_totp(
        session: AsyncSession,
        *,
        user: User,
        request_id: UUID,
        source_ip: str | None,
    ) -> dict[str, str]:
        locked_user = (
            await session.execute(select(User).where(User.id == user.id).with_for_update())
        ).scalar_one()
        if locked_user.totp_enabled:
            raise AppError(
                code=ErrorCode.MFA_ALREADY_ENABLED,
                message="TOTP MFA is already enabled on this account.",
                status_code=status.HTTP_409_CONFLICT,
            )

        secret = generate_totp_secret()
        locked_user.totp_secret_encrypted = encrypt_totp_secret(secret)
        locked_user.totp_last_used_step = None
        await AuditService.log_event(
            session,
            actor_id=locked_user.id,
            actor_role=locked_user.role,
            action="MFA_TOTP_SETUP_INITIATED",
            target_type="user",
            target_id=str(locked_user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()

        return {
            "secret": secret,
            "otpauth_uri": build_otpauth_uri(secret, locked_user.email),
            "issuer": "Joddi Lite",
            "account_name": locked_user.email,
        }

    @staticmethod
    async def verify_totp_setup(
        session: AsyncSession,
        *,
        user: User,
        code: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> list[str]:
        locked_user = (
            await session.execute(select(User).where(User.id == user.id).with_for_update())
        ).scalar_one()

        if locked_user.totp_enabled:
            raise AppError(
                code=ErrorCode.MFA_ALREADY_ENABLED,
                message="TOTP MFA is already enabled on this account.",
                status_code=status.HTTP_409_CONFLICT,
            )
        if not locked_user.totp_secret_encrypted:
            raise AppError(
                code=ErrorCode.MFA_NOT_ENABLED,
                message="Start TOTP setup before verifying.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        secret = decrypt_totp_secret(locked_user.totp_secret_encrypted)
        matched_step = verify_totp_code(secret, code)
        if matched_step is None:
            await AuditService.log_event(
                session,
                actor_id=locked_user.id,
                actor_role=locked_user.role,
                action="MFA_TOTP_ENABLE",
                target_type="user",
                target_id=str(locked_user.id),
                result=AuditResult.FAILURE,
                request_id=request_id,
                source_ip=source_ip,
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.MFA_INVALID_CODE,
                message="Invalid TOTP verification code.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        now = datetime.now(UTC)
        locked_user.totp_enabled = True
        locked_user.totp_verified_at = now
        locked_user.totp_last_used_step = matched_step

        await session.execute(
            delete(UserMfaBackupCode).where(UserMfaBackupCode.user_id == locked_user.id)
        )
        raw_codes = _generate_backup_codes()
        for raw_code in raw_codes:
            session.add(
                UserMfaBackupCode(
                    user_id=locked_user.id,
                    code_hash=hash_token(_normalize_backup_code(raw_code)),
                )
            )

        await AuditService.log_event(
            session,
            actor_id=locked_user.id,
            actor_role=locked_user.role,
            action="MFA_TOTP_ENABLED",
            target_type="user",
            target_id=str(locked_user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        return raw_codes

    @staticmethod
    async def _verify_totp_or_backup(
        session: AsyncSession,
        *,
        locked_user: User,
        code: str,
        now: datetime,
    ) -> str | None:
        """Verify 6-digit TOTP (updating last step) or consume a single-use backup code."""
        if not locked_user.totp_enabled or not locked_user.totp_secret_encrypted:
            return None

        secret = decrypt_totp_secret(locked_user.totp_secret_encrypted)
        matched_step = verify_totp_code(
            secret,
            code,
            now=now,
            last_used_step=locked_user.totp_last_used_step,
        )
        if matched_step is not None:
            locked_user.totp_last_used_step = matched_step
            return "totp"

        normalized = _normalize_backup_code(code)
        if len(normalized) >= 6:
            digest = hash_token(normalized)
            backup_row = (
                await session.execute(
                    select(UserMfaBackupCode)
                    .where(
                        UserMfaBackupCode.user_id == locked_user.id,
                        UserMfaBackupCode.code_hash == digest,
                        UserMfaBackupCode.used_at.is_(None),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if backup_row is not None:
                backup_row.used_at = now
                return "backup_code"

        return None

    @classmethod
    async def disable_totp(
        cls,
        session: AsyncSession,
        *,
        user: User,
        password: str,
        code: str,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        user_snapshot = (await session.execute(select(User).where(User.id == user.id))).scalar_one()

        if not user_snapshot.totp_enabled:
            raise AppError(
                code=ErrorCode.MFA_NOT_ENABLED,
                message="TOTP MFA is not currently enabled.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        pw_hash = user_snapshot.password_hash
        await session.rollback()
        password_ok = await verify_password_async(password, pw_hash)

        locked_user = (
            await session.execute(select(User).where(User.id == user.id).with_for_update())
        ).scalar_one()

        if not locked_user.totp_enabled:
            raise AppError(
                code=ErrorCode.MFA_NOT_ENABLED,
                message="TOTP MFA is not currently enabled.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if not password_ok:
            await AuditService.log_event(
                session,
                actor_id=locked_user.id,
                actor_role=locked_user.role,
                action="MFA_TOTP_DISABLE",
                target_type="user",
                target_id=str(locked_user.id),
                result=AuditResult.FAILURE,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "invalid_password"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.AUTH_INVALID_CREDENTIALS,
                message="Password is incorrect.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        now = datetime.now(UTC)
        method = await cls._verify_totp_or_backup(
            session, locked_user=locked_user, code=code, now=now
        )
        if method is None:
            await AuditService.log_event(
                session,
                actor_id=locked_user.id,
                actor_role=locked_user.role,
                action="MFA_TOTP_DISABLE",
                target_type="user",
                target_id=str(locked_user.id),
                result=AuditResult.FAILURE,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "invalid_mfa_code"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.MFA_INVALID_CODE,
                message="Invalid TOTP or backup code.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        locked_user.totp_enabled = False
        locked_user.totp_secret_encrypted = None
        locked_user.totp_verified_at = None
        locked_user.totp_last_used_step = None
        await session.execute(
            delete(UserMfaBackupCode).where(UserMfaBackupCode.user_id == locked_user.id)
        )
        await AuditService.log_event(
            session,
            actor_id=locked_user.id,
            actor_role=locked_user.role,
            action="MFA_TOTP_DISABLED",
            target_type="user",
            target_id=str(locked_user.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={"method": method},
        )
        await session.commit()

    @classmethod
    async def create_step_up_token(
        cls,
        session: AsyncSession,
        *,
        user: User,
        code: str,
        action: StepUpAction,
        amount_str: str,
        currency_code: CurrencyCode,
        request_id: UUID,
        source_ip: str | None,
    ) -> tuple[str, int]:
        amount = parse_monetary_amount(amount_str, currency_code)
        locked_user = (
            await session.execute(select(User).where(User.id == user.id).with_for_update())
        ).scalar_one()

        if not locked_user.totp_enabled:
            raise AppError(
                code=ErrorCode.MFA_ENROLLMENT_REQUIRED,
                message=(
                    "Enable TOTP two-factor authentication before performing step-up verification."
                ),
                status_code=status.HTTP_403_FORBIDDEN,
                details={"totp_enabled": False},
            )

        now = datetime.now(UTC)
        method = await cls._verify_totp_or_backup(
            session, locked_user=locked_user, code=code, now=now
        )
        if method is None:
            await AuditService.log_event(
                session,
                actor_id=locked_user.id,
                actor_role=locked_user.role,
                action="MFA_STEP_UP_VERIFICATION",
                target_type="step_up",
                target_id=action,
                result=AuditResult.FAILURE,
                request_id=request_id,
                source_ip=source_ip,
                details={"currency_code": currency_code.value},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.MFA_INVALID_CODE,
                message="Invalid TOTP or backup code.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        settings = get_settings()
        ttl_seconds = settings.mfa_step_up_token_ttl_seconds
        raw_token = generate_opaque_token(32)
        session.add(
            MfaStepUpToken(
                user_id=locked_user.id,
                token_hash=hash_token(raw_token),
                action=action,
                amount=amount,
                currency_code=currency_code.value,
                expires_at=now + timedelta(seconds=ttl_seconds),
            )
        )
        await AuditService.log_event(
            session,
            actor_id=locked_user.id,
            actor_role=locked_user.role,
            action="MFA_STEP_UP_VERIFIED",
            target_type="step_up",
            target_id=action,
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "method": method,
                "amount": format_monetary_amount(amount, currency_code),
                "currency_code": currency_code.value,
            },
        )
        await session.commit()
        return raw_token, ttl_seconds

    @classmethod
    async def require_step_up_if_needed(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        user: User,
        action: StepUpAction,
        amount: Decimal,
        currency_code: CurrencyCode,
        step_up_token: str | None,
        mfa_code: str | None,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        settings = get_settings()
        if not settings.mfa_step_up_enabled:
            return
        threshold = get_step_up_threshold(currency_code, settings)
        if amount <= threshold:
            return

        threshold_fmt = format_monetary_amount(threshold, currency_code)

        async with session_factory() as session:
            locked_user = (
                await session.execute(select(User).where(User.id == user.id).with_for_update())
            ).scalar_one()

            if not locked_user.totp_enabled:
                await AuditService.log_event(
                    session,
                    actor_id=locked_user.id,
                    actor_role=locked_user.role,
                    action="MFA_STEP_UP_DENIED",
                    target_type="step_up",
                    target_id=action,
                    result=AuditResult.DENIED,
                    request_id=request_id,
                    source_ip=source_ip,
                    details={
                        "reason": "mfa_enrollment_required",
                        "threshold": threshold_fmt,
                        "currency_code": currency_code.value,
                    },
                )
                await session.commit()
                raise AppError(
                    code=ErrorCode.MFA_ENROLLMENT_REQUIRED,
                    message=(
                        f"Transactions above {threshold_fmt} {currency_code.value} "
                        "require TOTP two-factor authentication. Enable MFA in Profile."
                    ),
                    status_code=status.HTTP_403_FORBIDDEN,
                    details={
                        "threshold": threshold_fmt,
                        "currency_code": currency_code.value,
                        "totp_enabled": False,
                    },
                )

            now = datetime.now(UTC)

            if step_up_token and step_up_token.strip():
                digest = hash_token(step_up_token.strip())
                token_row = (
                    await session.execute(
                        select(MfaStepUpToken)
                        .where(
                            MfaStepUpToken.token_hash == digest,
                            MfaStepUpToken.user_id == locked_user.id,
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()

                if (
                    token_row is not None
                    and token_row.consumed_at is None
                    and token_row.expires_at > now
                    and token_row.action == action
                    and token_row.currency_code == currency_code.value
                    and token_row.amount == amount
                ):
                    token_row.consumed_at = now
                    await session.commit()
                    return

                await AuditService.log_event(
                    session,
                    actor_id=locked_user.id,
                    actor_role=locked_user.role,
                    action="MFA_STEP_UP_DENIED",
                    target_type="step_up",
                    target_id=action,
                    result=AuditResult.DENIED,
                    request_id=request_id,
                    source_ip=source_ip,
                    details={
                        "reason": "invalid_or_expired_step_up_token",
                        "threshold": threshold_fmt,
                        "currency_code": currency_code.value,
                    },
                )
                await session.commit()
                raise AppError(
                    code=ErrorCode.MFA_STEP_UP_REQUIRED,
                    message=(
                        "Step-up MFA verification token is invalid, expired, or does not match."
                    ),
                    status_code=status.HTTP_403_FORBIDDEN,
                    details={
                        "threshold": threshold_fmt,
                        "currency_code": currency_code.value,
                        "totp_enabled": True,
                    },
                )

            if mfa_code and mfa_code.strip():
                method = await cls._verify_totp_or_backup(
                    session, locked_user=locked_user, code=mfa_code.strip(), now=now
                )
                if method is not None:
                    await AuditService.log_event(
                        session,
                        actor_id=locked_user.id,
                        actor_role=locked_user.role,
                        action="MFA_STEP_UP_VERIFIED",
                        target_type="step_up",
                        target_id=action,
                        result=AuditResult.SUCCESS,
                        request_id=request_id,
                        source_ip=source_ip,
                        details={"method": method, "currency_code": currency_code.value},
                    )
                    await session.commit()
                    return

                await AuditService.log_event(
                    session,
                    actor_id=locked_user.id,
                    actor_role=locked_user.role,
                    action="MFA_STEP_UP_DENIED",
                    target_type="step_up",
                    target_id=action,
                    result=AuditResult.FAILURE,
                    request_id=request_id,
                    source_ip=source_ip,
                    details={"reason": "invalid_inline_mfa_code"},
                )
                await session.commit()
                raise AppError(
                    code=ErrorCode.MFA_INVALID_CODE,
                    message="Invalid TOTP or backup code.",
                    status_code=status.HTTP_401_UNAUTHORIZED,
                )

            await AuditService.log_event(
                session,
                actor_id=locked_user.id,
                actor_role=locked_user.role,
                action="MFA_STEP_UP_DENIED",
                target_type="step_up",
                target_id=action,
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={
                    "reason": "step_up_missing",
                    "threshold": threshold_fmt,
                    "currency_code": currency_code.value,
                },
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.MFA_STEP_UP_REQUIRED,
                message=(
                    f"Transactions above {threshold_fmt} {currency_code.value} "
                    "require step-up MFA verification."
                ),
                status_code=status.HTTP_403_FORBIDDEN,
                details={
                    "threshold": threshold_fmt,
                    "currency_code": currency_code.value,
                    "totp_enabled": True,
                },
            )
