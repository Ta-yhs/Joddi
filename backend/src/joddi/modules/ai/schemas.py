"""Pydantic v2 request and response schemas for AI Finance Assistant matching OpenAPI 3.1."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from joddi.core.enums import AIMessageRole, LanguageCode
from joddi.core.pagination import PaginationMeta
from joddi.modules.ai.models import AIConversation, AIMessage


class CreateConversationRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    language: LanguageCode | None = None


class ConversationSummary(BaseModel):
    id: UUID
    title: str
    language: LanguageCode
    created_at: datetime
    updated_at: datetime
    expires_at: datetime

    @classmethod
    def from_orm_conversation(cls, conv: AIConversation) -> ConversationSummary:
        return cls(
            id=conv.id,
            title=conv.title,
            language=LanguageCode(conv.language),
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            expires_at=conv.expires_at,
        )


class DataPeriodResponse(BaseModel):
    from_date: date
    to_date: date


class AiMessageResponse(BaseModel):
    id: UUID
    role: AIMessageRole
    content: str
    tools_used: list[str] | None = None
    data_period: DataPeriodResponse | None = None
    validation_status: Literal["VERIFIED", "FALLBACK", "NOT_APPLICABLE"] | None = None
    created_at: datetime

    @classmethod
    def from_orm_message(
        cls,
        msg: AIMessage,
        *,
        validation_status: Literal["VERIFIED", "FALLBACK", "NOT_APPLICABLE"] | None = None,
    ) -> AiMessageResponse:
        period: DataPeriodResponse | None = None
        if isinstance(msg.data_period, dict):
            raw_from = msg.data_period.get("from_date")
            raw_to = msg.data_period.get("to_date")
            if isinstance(raw_from, str) and isinstance(raw_to, str):
                period = DataPeriodResponse(
                    from_date=date.fromisoformat(raw_from),
                    to_date=date.fromisoformat(raw_to),
                )
        return cls(
            id=msg.id,
            role=AIMessageRole(msg.role),
            content=msg.content,
            tools_used=list(msg.tools_used) if msg.tools_used is not None else None,
            data_period=period,
            validation_status=validation_status,
            created_at=msg.created_at,
        )


class ConversationDetail(ConversationSummary):
    messages: list[AiMessageResponse]


class PaginatedConversations(BaseModel):
    items: list[ConversationSummary]
    pagination: PaginationMeta


class SendAiMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


class AiTurnResponse(BaseModel):
    user_message_id: UUID
    assistant_message: AiMessageResponse
