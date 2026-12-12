"""Opaque base64url keyset cursor pagination utilities."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from uuid import UUID

from fastapi import status
from pydantic import BaseModel

from joddi.core.errors import AppError, ErrorCode


class PaginationMeta(BaseModel):
    limit: int
    next_cursor: str | None
    has_more: bool


def encode_cursor(created_at: datetime, item_id: UUID) -> str:
    """Encode (created_at, id) pair as an opaque URL-safe base64 cursor."""
    payload = json.dumps(
        {"created_at": created_at.isoformat(), "id": str(item_id)},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode cursor back into (created_at, id) or raise 400 INVALID_REQUEST."""
    try:
        padding = "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(cursor + padding).decode("utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Cursor payload must be an object.")
        created_at = datetime.fromisoformat(str(parsed["created_at"]))
        if created_at.tzinfo is None:
            raise ValueError("Cursor timestamp must include timezone offset.")
        item_id = UUID(str(parsed["id"]))
        return created_at, item_id
    except Exception as exc:
        raise AppError(
            code=ErrorCode.INVALID_REQUEST,
            message="Invalid pagination cursor.",
            status_code=status.HTTP_400_BAD_REQUEST,
        ) from exc
