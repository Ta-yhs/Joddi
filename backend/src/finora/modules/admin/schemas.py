"""Pydantic v2 request and response schemas for Mini Admin & Integrity matching OpenAPI 3.1."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from finora.core.enums import (
    AuditResult,
    ReconciliationRunType,
    ReconciliationStatus,
    TransactionStatus,
)
from finora.core.pagination import PaginationMeta
from finora.modules.admin.models import ReconciliationRun
from finora.modules.audit.models import AuditLog
from finora.modules.transactions.schemas import TransactionResponse


class AdminReasonRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("reason", mode="after")
    @classmethod
    def strip_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 5:
            raise ValueError("Reason must contain at least 5 non-whitespace characters.")
        return cleaned


class ReversalResponse(BaseModel):
    reversal_transaction: TransactionResponse
    original_transaction_status: TransactionStatus


class ReconciliationRunResponse(BaseModel):
    id: UUID
    triggered_by_user_id: UUID | None = None
    run_type: ReconciliationRunType
    status: ReconciliationStatus
    checks_summary: dict[str, Any]
    discrepancies: list[dict[str, Any]] | None = None
    started_at: datetime
    completed_at: datetime | None = None

    @classmethod
    def from_orm_run(cls, run: ReconciliationRun) -> ReconciliationRunResponse:
        return cls(
            id=run.id,
            triggered_by_user_id=run.triggered_by_user_id,
            run_type=ReconciliationRunType(run.run_type),
            status=ReconciliationStatus(run.status),
            checks_summary=run.checks_summary,
            discrepancies=run.discrepancies,
            started_at=run.started_at,
            completed_at=run.completed_at,
        )


class PaginatedReconciliations(BaseModel):
    items: list[ReconciliationRunResponse]
    pagination: PaginationMeta


class AuditLogEntry(BaseModel):
    id: UUID
    actor_id: UUID | None = None
    actor_role: str
    action: str
    target_type: str
    target_id: str
    result: AuditResult
    request_id: UUID
    source_ip: str | None = None
    details: dict[str, Any] | None = None
    created_at: datetime

    @classmethod
    def from_orm_audit(cls, entry: AuditLog) -> AuditLogEntry:
        return cls(
            id=entry.id,
            actor_id=entry.actor_id,
            actor_role=entry.actor_role,
            action=entry.action,
            target_type=entry.target_type,
            target_id=entry.target_id,
            result=AuditResult(entry.result),
            request_id=entry.request_id,
            source_ip=str(entry.source_ip) if entry.source_ip is not None else None,
            details=entry.details,
            created_at=entry.created_at,
        )


class PaginatedAuditLogs(BaseModel):
    items: list[AuditLogEntry]
    pagination: PaginationMeta
