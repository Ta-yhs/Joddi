"""Swappable AI Provider abstraction with DeepSeek (OpenAI-compatible) and Mock adapters."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from openai import AsyncOpenAI

from finora.core.config import Settings, get_settings


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str
    tool_call_id: str | None = None
    name: str | None = None


@dataclass(frozen=True)
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class AIProviderResponse:
    content: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    model: str = ""


class AIProvider(Protocol):
    """Untrusted LLM provider interface (SRS Section 3.1 & FR-AI-007)."""

    async def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> AIProviderResponse: ...


class DeepSeekProvider:
    """DeepSeek API adapter using the OpenAI-compatible async client."""

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float = 30.0) -> None:
        self._model = model
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
        )

    async def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> AIProviderResponse:
        formatted_messages: list[dict[str, Any]] = []
        for msg in messages:
            entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.tool_call_id is not None:
                entry["tool_call_id"] = msg.tool_call_id
            if msg.name is not None:
                entry["name"] = msg.name
            formatted_messages.append(entry)

        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": formatted_messages,
            "temperature": 0.2,
        }
        if tools:
            kwargs["tools"] = tools

        completion = await self._client.chat.completions.create(**kwargs)
        choice = completion.choices[0].message

        parsed_tool_calls: list[ToolCallRequest] = []
        if choice.tool_calls:
            for tc in choice.tool_calls:
                raw_args = tc.function.arguments or "{}"
                args_dict = json.loads(raw_args) if isinstance(raw_args, str) else {}
                parsed_tool_calls.append(
                    ToolCallRequest(
                        id=tc.id,
                        name=tc.function.name,
                        arguments=args_dict if isinstance(args_dict, dict) else {},
                    )
                )

        return AIProviderResponse(
            content=choice.content or "",
            tool_calls=parsed_tool_calls,
            model=completion.model,
        )


class MockAIProvider:
    """Deterministic zero-cost AI provider for automated tests, CI, and offline dev."""

    async def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> AIProviderResponse:
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        is_thai = any("\u0e00" <= ch <= "\u0e7f" for ch in last_user)
        if is_thai:
            reply = "[Mock AI] ระบบผู้ช่วยการเงินจำลองพร้อมใช้งาน (โหมดทดสอบ)"
        else:
            reply = "[Mock AI] Simulated finance assistant is ready (test mode)."
        return AIProviderResponse(content=reply, tool_calls=[], model="mock-finora-v1")


def get_ai_provider(settings: Settings | None = None) -> AIProvider:
    """Instantiate configured AI provider (DeepSeek or Mock)."""
    cfg = settings or get_settings()
    if cfg.ai_provider == "deepseek":
        if not cfg.ai_api_key:
            raise ValueError("AI_API_KEY must be set when AI_PROVIDER=deepseek")
        return DeepSeekProvider(
            api_key=cfg.ai_api_key,
            base_url=cfg.ai_base_url,
            model=cfg.ai_model,
            timeout=cfg.ai_timeout_seconds,
        )
    return MockAIProvider()
