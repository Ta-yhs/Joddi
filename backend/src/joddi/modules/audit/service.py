"""Append-only audit logging service with automatic secret & PII redaction (FR-AUD-001)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import AuditResult
from joddi.core.security import mask_account_number
from joddi.modules.audit.models import AuditLog

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "csrf",
    "backup_code",
    "mfa_code",
    "totp_code",
)

_ACCOUNT_NUMBER_KEYS = frozenset(
    {
        "account_number",
        "source_account_number",
        "destination_account_number",
    }
)


def _redact_value(key: str, value: Any) -> Any:
    lowered = key.lower()
    if any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS):
        return "[REDACTED]"
    if lowered in _ACCOUNT_NUMBER_KEYS and isinstance(value, str):
        return mask_account_number(value)
    if isinstance(value, dict):
        return {str(k): _redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(key, item) for item in value]
    return value


def redact_details(details: dict[str, Any] | None) -> dict[str, Any] | None:
    """Recursively redact secrets, credentials, tokens, and full account numbers."""
    if details is None:
        return None
    return {str(k): _redact_value(str(k), v) for k, v in details.items()}


class AuditService:
    """Writes append-only audit events into the immutable audit_logs table."""

    @staticmethod
    async def log_event(
        session: AsyncSession,
        *,
        actor_id: UUID | None,
        actor_role: str,
        action: str,
        target_type: str,
        target_id: str,
        result: AuditResult,
        request_id: UUID,
        source_ip: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            actor_id=actor_id,
            actor_role=actor_role[:20],
            action=action[:64],
            target_type=target_type[:64],
            target_id=target_id[:64],
            result=result.value,
            request_id=request_id,
            source_ip=source_ip,
            details=redact_details(details),
        )
        session.add(entry)
        return entry
