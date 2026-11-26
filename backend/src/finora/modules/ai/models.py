"""SQLAlchemy ORM models for AI Assistant: ai_conversations, ai_messages, ai_tool_calls."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finora.core.database import Base
from finora.core.enums import LanguageCode


class AIConversation(Base):
    """Customer AI chat session with 90-day retention (FR-AI-001)."""

    __tablename__ = "ai_conversations"
    __table_args__ = (
        CheckConstraint("language IN ('en', 'th')", name="ai_conversations_language_valid"),
        Index("ix_ai_conversations_user_updated", "user_id", text("updated_at DESC")),
        Index("ix_ai_conversations_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    language: Mapped[str] = mapped_column(
        String(5), nullable=False, default=LanguageCode.EN.value, server_default="en"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    messages: Mapped[list[AIMessage]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", passive_deletes=True
    )


class AIMessage(Base):
    """Individual USER or ASSISTANT message with tools_used and data_period UI metadata."""

    __tablename__ = "ai_messages"
    __table_args__ = (
        CheckConstraint("role IN ('USER', 'ASSISTANT')", name="ai_messages_role_valid"),
        Index("ix_ai_messages_conversation_created", "conversation_id", text("created_at ASC")),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    conversation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tools_used: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    data_period: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    conversation: Mapped[AIConversation] = relationship(back_populates="messages")


class AIToolCall(Base):
    """Security and observability telemetry for every AI read-only tool invocation."""

    __tablename__ = "ai_tool_calls"
    __table_args__ = (
        CheckConstraint("result_size >= 0", name="ai_tool_calls_result_size_non_negative"),
        CheckConstraint("latency_ms >= 0", name="ai_tool_calls_latency_ms_non_negative"),
        CheckConstraint(
            "outcome IN ('SUCCESS', 'ERROR', 'DENIED')", name="ai_tool_calls_outcome_valid"
        ),
        Index("ix_ai_tool_calls_user_created", "user_id", text("created_at DESC")),
        Index("ix_ai_tool_calls_conversation_id", "conversation_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    conversation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    message_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    argument_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_size: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
