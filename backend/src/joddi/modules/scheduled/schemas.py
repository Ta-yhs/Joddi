"""Pydantic v2 request and response schemas for Scheduled Transfers."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from joddi.core.enums import CurrencyCode, TransactionCategory
from joddi.core.money import format_monetary_amount, parse_monetary_amount
from joddi.modules.scheduled.models import ScheduledTransfer, ScheduledTransferRun

ScheduleType = Literal["ONE_TIME", "MONTHLY"]
ScheduleStatus = Literal["ACTIVE", "PAUSED", "COMPLETED", "CANCELLED"]
ScheduleRunStatus = Literal["PROCESSING", "SUCCEEDED", "FAILED"]


class CreateScheduledTransferRequest(BaseModel):
    source_account_id: UUID
    destination_account_number: str = Field(min_length=6, max_length=32)
    amount: str
    currency_code: CurrencyCode
    category: TransactionCategory = TransactionCategory.TRANSFER
    schedule_type: ScheduleType
    scheduled_at: datetime | None = None
    day_of_month: int | None = Field(default=None, ge=1, le=31)
    description: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_schedule(self) -> CreateScheduledTransferRequest:
        parse_monetary_amount(self.amount, self.currency_code)
        if self.schedule_type == "ONE_TIME" and self.scheduled_at is None:
            raise ValueError("scheduled_at is required for ONE_TIME schedules.")
        if (
            self.schedule_type == "MONTHLY"
            and self.day_of_month is None
            and self.scheduled_at is None
        ):
            raise ValueError("day_of_month or scheduled_at is required for MONTHLY schedules.")
        return self


class UpdateScheduledTransferRequest(BaseModel):
    action: Literal["PAUSE", "RESUME", "CANCEL"]


class ScheduledTransferRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scheduled_for: datetime
    status: ScheduleRunStatus
    transaction_id: UUID | None = None
    error_code: str | None = None
    error_message: str | None = None
    executed_at: datetime


class ScheduledTransferResponse(BaseModel):
    id: UUID
    source_account_id: UUID
    destination_account_number: str
    amount: str
    currency_code: CurrencyCode
    category: TransactionCategory
    schedule_type: ScheduleType
    day_of_month: int | None = None
    next_run_at: datetime
    last_run_at: datetime | None = None
    status: ScheduleStatus
    description: str | None = None
    failure_count: int
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime
    recent_runs: list[ScheduledTransferRunResponse] = Field(default_factory=list)

    @classmethod
    def from_orm_schedule(
        cls,
        row: ScheduledTransfer,
        runs: list[ScheduledTransferRun] | None = None,
    ) -> ScheduledTransferResponse:
        currency = CurrencyCode(row.currency_code)
        return cls(
            id=row.id,
            source_account_id=row.source_account_id,
            destination_account_number=row.destination_account_number,
            amount=format_monetary_amount(row.amount, currency),
            currency_code=currency,
            category=TransactionCategory(row.category),
            schedule_type=cast(ScheduleType, row.schedule_type),
            day_of_month=row.day_of_month,
            next_run_at=row.next_run_at,
            last_run_at=row.last_run_at,
            status=cast(ScheduleStatus, row.status),
            description=row.description,
            failure_count=row.failure_count,
            last_error=row.last_error,
            created_at=row.created_at,
            updated_at=row.updated_at,
            recent_runs=[ScheduledTransferRunResponse.model_validate(run) for run in (runs or [])],
        )


class ScheduledTransferListResponse(BaseModel):
    items: list[ScheduledTransferResponse]


class ProcessDueScheduledResponse(BaseModel):
    processed: int
    succeeded: int
    failed: int
    skipped: int
