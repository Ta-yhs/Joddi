"""Pydantic v2 request and response schemas for saved beneficiaries."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from joddi.core.enums import CurrencyCode


class CreateBeneficiaryRequest(BaseModel):
    account_number: str = Field(min_length=6, max_length=32)
    nickname: str = Field(min_length=1, max_length=80)

    @field_validator("account_number", mode="after")
    @classmethod
    def clean_account_number(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 6:
            raise ValueError("Account number must be at least 6 characters.")
        return cleaned

    @field_validator("nickname", mode="after")
    @classmethod
    def clean_nickname(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Nickname cannot be blank.")
        return cleaned


class UpdateBeneficiaryRequest(BaseModel):
    nickname: str = Field(min_length=1, max_length=80)

    @field_validator("nickname", mode="after")
    @classmethod
    def clean_nickname(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Nickname cannot be blank.")
        return cleaned


class BeneficiaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_number: str
    nickname: str
    recipient_display_name: str
    currency_code: CurrencyCode
    created_at: datetime
    updated_at: datetime


class BeneficiaryListResponse(BaseModel):
    items: list[BeneficiaryResponse]
