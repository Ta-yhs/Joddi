"""Pydantic v2 request and response schemas for Identity & Sessions matching OpenAPI 3.1."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from joddi.core.enums import CurrencyCode, LanguageCode, UserRole, UserStatus
from joddi.core.money import parse_monetary_amount


def _validate_iana_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Invalid IANA timezone: {value}") from exc
    return value


class RegisterRequest(BaseModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=12, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)
    preferred_language: LanguageCode = LanguageCode.EN
    timezone: str = Field(default="Asia/Vientiane", max_length=64)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("display_name", mode="after")
    @classmethod
    def strip_display_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Display name cannot be blank.")
        return cleaned

    @field_validator("timezone", mode="after")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        return _validate_iana_timezone(v)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    display_name: str
    role: UserRole
    preferred_language: LanguageCode
    timezone: str
    status: UserStatus
    totp_enabled: bool = False
    email_verified: bool = False
    email_verified_at: datetime | None = None
    created_at: datetime


class MobileTokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class RegisterResponse(BaseModel):
    user: UserResponse


class LoginResponse(BaseModel):
    user: UserResponse
    access_token_expires_in: int
    tokens: MobileTokenPair | None = None


class RefreshRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=1)


class RefreshResponse(BaseModel):
    access_token_expires_in: int
    tokens: MobileTokenPair | None = None


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=1)


class UpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    preferred_language: LanguageCode | None = None
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("display_name", mode="after")
    @classmethod
    def strip_display_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Display name cannot be blank.")
        return cleaned

    @field_validator("timezone", mode="after")
    @classmethod
    def validate_timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_iana_timezone(v)


class MfaStatusResponse(BaseModel):
    totp_enabled: bool
    totp_verified_at: datetime | None = None
    backup_codes_remaining: int
    step_up_enabled: bool
    thresholds_by_currency: dict[str, str]


class MfaTotpSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str
    issuer: str
    account_name: str


class MfaTotpVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class MfaTotpVerifyResponse(BaseModel):
    enabled: Literal[True] = True
    backup_codes: list[str]


class MfaTotpDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=16)


class MfaStepUpRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)
    action: Literal["TRANSFER", "WITHDRAWAL", "SCHEDULED_TRANSFER"]
    amount: str
    currency_code: CurrencyCode

    @model_validator(mode="after")
    def validate_amount_precision(self) -> MfaStepUpRequest:
        parse_monetary_amount(self.amount, self.currency_code)
        return self


class MfaStepUpResponse(BaseModel):
    step_up_token: str
    expires_in: int


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)


class VerifyEmailResponse(BaseModel):
    verified: Literal[True] = True
    email: EmailStr


class ResendVerificationRequest(BaseModel):
    email: EmailStr

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)


class MessageResponse(BaseModel):
    message: str
