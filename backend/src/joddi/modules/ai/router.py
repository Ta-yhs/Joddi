"""FastAPI router for /api/v1/ai endpoints (SSE streaming + JSON + dual per-user rate limits)."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.config import get_settings
from joddi.core.database import get_db_session
from joddi.core.errors import AppError, ErrorCode
from joddi.core.rate_limit import check_rate_limit
from joddi.modules.ai.provider import AIProvider, get_ai_provider
from joddi.modules.ai.schemas import (
    AiTurnResponse,
    ConversationDetail,
    ConversationSummary,
    CreateConversationRequest,
    PaginatedConversations,
    SendAiMessageRequest,
)
from joddi.modules.ai.service import AIService, ExecutedAITurn
from joddi.modules.identity.dependencies import (
    get_client_ip,
    get_request_id,
    require_customer,
    verify_csrf,
)
from joddi.modules.identity.models import User

ai_router = APIRouter(prefix="/api/v1/ai", tags=["AI Assistant"])


def get_ai_provider_dep() -> AIProvider:
    """FastAPI dependency returning the configured AIProvider (overridable in tests)."""
    return get_ai_provider()


async def _enforce_ai_rate_limits(
    request: Request,
    response: Response,
    current_user: User = Depends(require_customer),
) -> None:
    """Enforce per-user AI rate limits: default 10/minute and 200/day (FR-AI-007)."""
    settings = get_settings()
    minute_limit = settings.ai_rate_limit_per_minute
    day_limit = settings.ai_rate_limit_per_day

    min_allowed, min_rem, min_reset = await check_rate_limit(
        f"rl:ai:min:{current_user.id}",
        limit=minute_limit,
        window_seconds=60,
    )
    headers = {
        "X-RateLimit-Limit": str(minute_limit),
        "X-RateLimit-Remaining": str(min_rem),
        "X-RateLimit-Reset": str(min_reset),
    }
    request.state.rate_limit_headers = headers
    for k, v in headers.items():
        response.headers[k] = v

    if not min_allowed:
        retry_after = max(1, min_reset - int(time.time()))
        raise AppError(
            code=ErrorCode.RATE_LIMIT_EXCEEDED,
            message="AI assistant per-minute rate limit exceeded. Please wait before retrying.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={**headers, "Retry-After": str(retry_after)},
        )

    day_allowed, _day_rem, day_reset = await check_rate_limit(
        f"rl:ai:day:{current_user.id}",
        limit=day_limit,
        window_seconds=86_400,
    )
    if not day_allowed:
        retry_after = max(1, day_reset - int(time.time()))
        raise AppError(
            code=ErrorCode.RATE_LIMIT_EXCEEDED,
            message="AI assistant daily message limit reached.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={**headers, "Retry-After": str(retry_after)},
        )


def _format_sse_event(event: str, payload: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _stream_validated_turn(turn: ExecutedAITurn) -> AsyncIterator[str]:
    """Emit structured SSE lifecycle events (status -> token chunks -> done)."""
    if turn.tools_called:
        yield _format_sse_event(
            "status",
            {"phase": "calling_tools", "tools": turn.tools_called},
        )

    content = turn.response.assistant_message.content
    chunk_size = 48
    for idx in range(0, len(content), chunk_size):
        yield _format_sse_event("token", {"delta": content[idx : idx + chunk_size]})

    yield _format_sse_event("done", turn.response.model_dump(mode="json"))


@ai_router.post(
    "/conversations",
    status_code=status.HTTP_201_CREATED,
    response_model=ConversationSummary,
    operation_id="createAiConversation",
    dependencies=[Depends(verify_csrf)],
)
async def create_ai_conversation(
    payload: CreateConversationRequest,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> ConversationSummary:
    conv = await AIService.create_conversation(session, user=current_user, data=payload)
    return ConversationSummary.from_orm_conversation(conv)


@ai_router.get(
    "/conversations",
    status_code=status.HTTP_200_OK,
    response_model=PaginatedConversations,
    operation_id="listAiConversations",
)
async def list_ai_conversations(
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedConversations:
    return await AIService.list_conversations(
        session, user=current_user, cursor=cursor, limit=limit
    )


@ai_router.get(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_200_OK,
    response_model=ConversationDetail,
    operation_id="getAiConversation",
)
async def get_ai_conversation(
    conversation_id: UUID,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> ConversationDetail:
    return await AIService.get_conversation_detail(
        session,
        user=current_user,
        conversation_id=conversation_id,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )


@ai_router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteAiConversation",
    dependencies=[Depends(verify_csrf)],
)
async def delete_ai_conversation(
    conversation_id: UUID,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await AIService.delete_conversation(
        session,
        user=current_user,
        conversation_id=conversation_id,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )


@ai_router.post(
    "/conversations/{conversation_id}/messages",
    status_code=status.HTTP_200_OK,
    response_model=AiTurnResponse,
    operation_id="sendAiMessage",
    dependencies=[Depends(verify_csrf), Depends(_enforce_ai_rate_limits)],
)
async def send_ai_message(
    conversation_id: UUID,
    payload: SendAiMessageRequest,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
    provider: AIProvider = Depends(get_ai_provider_dep),
) -> AiTurnResponse | StreamingResponse:
    turn = await AIService.send_message(
        session,
        user=current_user,
        conversation_id=conversation_id,
        content=payload.content,
        provider=provider,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )

    accept = request.headers.get("Accept", "")
    if "text/event-stream" in accept:
        return StreamingResponse(
            _stream_validated_turn(turn),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return turn.response
