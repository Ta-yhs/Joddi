"""AI Finance Assistant orchestration service (FR-AI-001 through FR-AI-007)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import status
from sqlalchemy import delete, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import AIMessageRole, AuditResult, LanguageCode
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import VIENTIANE_TZ
from joddi.core.pagination import PaginationMeta, decode_cursor, encode_cursor
from joddi.modules.ai.models import AIConversation, AIMessage
from joddi.modules.ai.prompts import build_system_prompt, detect_response_language
from joddi.modules.ai.provider import AIProvider, ChatMessage
from joddi.modules.ai.schemas import (
    AiMessageResponse,
    AiTurnResponse,
    ConversationDetail,
    ConversationSummary,
    CreateConversationRequest,
    PaginatedConversations,
)
from joddi.modules.ai.tools import (
    OPENAI_TOOL_DEFINITIONS,
    AIToolExecutor,
    ExecutedToolResult,
)
from joddi.modules.ai.validator import (
    build_safe_fallback_response,
    validate_numeric_claims,
)
from joddi.modules.audit.service import AuditService
from joddi.modules.identity.models import User

CONVERSATION_RETENTION = timedelta(days=90)
MAX_CONTEXT_MESSAGES = 20
MAX_TOOL_ROUNDS = 3
logger = logging.getLogger("joddi.ai")


@dataclass(frozen=True)
class ExecutedAITurn:
    """Completed, validated AI turn ready for JSON response or SSE streaming."""

    response: AiTurnResponse
    tools_called: list[str]


class AIService:
    """Manages AI conversations and orchestrates read-only tool-calling with numeric validation."""

    @staticmethod
    async def create_conversation(
        session: AsyncSession,
        *,
        user: User,
        data: CreateConversationRequest,
    ) -> AIConversation:
        now = datetime.now(UTC)
        lang = data.language or LanguageCode(user.preferred_language)
        title = (data.title or "").strip() or (
            "การสนทนาใหม่" if lang == LanguageCode.TH else "New Conversation"
        )
        conv = AIConversation(
            user_id=user.id,
            title=title[:120],
            language=lang.value,
            expires_at=now + CONVERSATION_RETENTION,
        )
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        return conv

    @staticmethod
    async def list_conversations(
        session: AsyncSession,
        *,
        user: User,
        cursor: str | None = None,
        limit: int = 20,
    ) -> PaginatedConversations:
        now = datetime.now(UTC)
        stmt = select(AIConversation).where(
            AIConversation.user_id == user.id,
            AIConversation.expires_at > now,
        )
        if cursor is not None:
            cursor_updated_at, cursor_id = decode_cursor(cursor)
            stmt = stmt.where(
                tuple_(AIConversation.updated_at, AIConversation.id)
                < (cursor_updated_at, cursor_id)
            )
        stmt = stmt.order_by(AIConversation.updated_at.desc(), AIConversation.id.desc()).limit(
            limit + 1
        )

        rows = list((await session.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        next_cursor = (
            encode_cursor(page_rows[-1].updated_at, page_rows[-1].id)
            if has_more and page_rows
            else None
        )
        return PaginatedConversations(
            items=[ConversationSummary.from_orm_conversation(c) for c in page_rows],
            pagination=PaginationMeta(limit=limit, next_cursor=next_cursor, has_more=has_more),
        )

    @staticmethod
    async def _get_owned_conversation_or_404(
        session: AsyncSession,
        *,
        user: User,
        conversation_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> AIConversation:
        now = datetime.now(UTC)
        conv = (
            await session.execute(
                select(AIConversation).where(AIConversation.id == conversation_id)
            )
        ).scalar_one_or_none()
        if conv is None or conv.expires_at <= now:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Conversation not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if conv.user_id != user.id:
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="AUTHZ_DENIED",
                target_type="ai_conversation",
                target_id=str(conversation_id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "ai_conversation_ownership_mismatch"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Conversation not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return conv

    @classmethod
    async def get_conversation_detail(
        cls,
        session: AsyncSession,
        *,
        user: User,
        conversation_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> ConversationDetail:
        conv = await cls._get_owned_conversation_or_404(
            session,
            user=user,
            conversation_id=conversation_id,
            request_id=request_id,
            source_ip=source_ip,
        )
        msgs = list(
            (
                await session.execute(
                    select(AIMessage)
                    .where(AIMessage.conversation_id == conv.id)
                    .order_by(AIMessage.created_at.asc(), AIMessage.id.asc())
                )
            )
            .scalars()
            .all()
        )
        summary = ConversationSummary.from_orm_conversation(conv)
        return ConversationDetail(
            **summary.model_dump(),
            messages=[AiMessageResponse.from_orm_message(m) for m in msgs],
        )

    @classmethod
    async def delete_conversation(
        cls,
        session: AsyncSession,
        *,
        user: User,
        conversation_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        conv = await cls._get_owned_conversation_or_404(
            session,
            user=user,
            conversation_id=conversation_id,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.execute(delete(AIConversation).where(AIConversation.id == conv.id))
        await session.commit()

    @classmethod
    async def send_message(
        cls,
        session: AsyncSession,
        *,
        user: User,
        conversation_id: UUID,
        content: str,
        provider: AIProvider,
        request_id: UUID,
        source_ip: str | None,
    ) -> ExecutedAITurn:
        conv = await cls._get_owned_conversation_or_404(
            session,
            user=user,
            conversation_id=conversation_id,
            request_id=request_id,
            source_ip=source_ip,
        )
        cleaned_content = content.strip()
        if not cleaned_content:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                message="Message content cannot be blank.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )

        # Load recent context (up to 20 recent messages, FR-AI-001)
        recent_rows = list(
            (
                await session.execute(
                    select(AIMessage)
                    .where(AIMessage.conversation_id == conv.id)
                    .order_by(AIMessage.created_at.desc(), AIMessage.id.desc())
                    .limit(MAX_CONTEXT_MESSAGES)
                )
            )
            .scalars()
            .all()
        )
        recent_rows.reverse()

        reply_lang = detect_response_language(cleaned_content, LanguageCode(conv.language))
        today_vientiane = datetime.now(VIENTIANE_TZ).date()
        prompt_messages: list[ChatMessage] = [
            ChatMessage(role="system", content=build_system_prompt(reply_lang, today_vientiane))
        ]
        for prev in recent_rows:
            prompt_messages.append(
                ChatMessage(
                    role="user" if prev.role == AIMessageRole.USER.value else "assistant",
                    content=prev.content,
                )
            )
        prompt_messages.append(ChatMessage(role="user", content=cleaned_content))

        # Persist user message first
        user_msg = AIMessage(
            conversation_id=conv.id,
            role=AIMessageRole.USER.value,
            content=cleaned_content,
        )
        session.add(user_msg)
        await session.flush()

        # Tool-calling orchestration loop
        executed_tools: list[ExecutedToolResult] = []
        draft_content = ""

        try:
            for _ in range(MAX_TOOL_ROUNDS):
                provider_resp = await provider.complete(
                    prompt_messages, tools=OPENAI_TOOL_DEFINITIONS
                )
                if not provider_resp.tool_calls:
                    draft_content = provider_resp.content.strip()
                    break

                prompt_messages.append(
                    ChatMessage(
                        role="assistant",
                        content=provider_resp.content,
                        tool_calls=provider_resp.tool_calls,
                    )
                )
                for tc in provider_resp.tool_calls:
                    tool_result = await AIToolExecutor.execute(
                        session,
                        user=user,
                        conversation_id=conv.id,
                        tool_call_id=tc.id,
                        tool_name=tc.name,
                        raw_arguments=tc.arguments,
                        request_id=request_id,
                        source_ip=source_ip,
                    )
                    executed_tools.append(tool_result)
                    prompt_messages.append(
                        ChatMessage(
                            role="tool",
                            tool_call_id=tc.id,
                            name=tc.name,
                            content=json.dumps(
                                tool_result.payload, ensure_ascii=False, separators=(",", ":")
                            ),
                        )
                    )
            else:
                # Reached max tool rounds; request final prose answer without additional tools
                final_resp = await provider.complete(prompt_messages, tools=None)
                draft_content = final_resp.content.strip()

            # Numeric claim validation with single regeneration retry + safe fallback (FR-AI-004)
            validation = validate_numeric_claims(draft_content, executed_tools)
            if not validation.valid:
                correction = (
                    "NUMERIC VALIDATION FAILED. Your previous draft contained unverified "
                    f"monetary figure(s): {', '.join(validation.mismatched_values)}. "
                    "Regenerate your response quoting ONLY exact numbers present in the "
                    "tool outputs above. Do not perform arithmetic or invent figures."
                )
                retry_messages = [
                    *prompt_messages,
                    ChatMessage(role="assistant", content=draft_content),
                    ChatMessage(role="user", content=correction),
                ]
                retry_resp = await provider.complete(retry_messages, tools=None)
                retry_draft = retry_resp.content.strip()
                retry_validation = validate_numeric_claims(retry_draft, executed_tools)
                if retry_validation.valid:
                    draft_content = retry_draft
                    validation = retry_validation
                else:
                    draft_content = build_safe_fallback_response(reply_lang, executed_tools)
                    validation = retry_validation
        except AppError:
            await session.rollback()
            raise
        except Exception as exc:
            await session.rollback()
            logger.warning("AI provider request failed (%s): %s", type(exc).__name__, exc)
            raise AppError(
                code=ErrorCode.AI_PROVIDER_UNAVAILABLE,
                message="The AI assistant provider is temporarily unavailable. "
                "All banking features remain operational.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            ) from exc

        tools_used = list(dict.fromkeys(r.tool_name for r in executed_tools)) or None
        data_period = next((r.data_period for r in reversed(executed_tools) if r.data_period), None)

        assistant_msg = AIMessage(
            conversation_id=conv.id,
            role=AIMessageRole.ASSISTANT.value,
            content=draft_content,
            tools_used=tools_used,
            data_period=data_period,
        )
        session.add(assistant_msg)
        await session.flush()

        for tool_res in executed_tools:
            session.add(
                AIToolExecutor.build_tool_call_orm(
                    user_id=user.id,
                    conversation_id=conv.id,
                    message_id=assistant_msg.id,
                    result=tool_res,
                )
            )

        conv.updated_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(assistant_msg)

        turn_response = AiTurnResponse(
            user_message_id=user_msg.id,
            assistant_message=AiMessageResponse.from_orm_message(
                assistant_msg, validation_status=validation.status
            ),
        )
        return ExecutedAITurn(
            response=turn_response,
            tools_called=tools_used or [],
        )
