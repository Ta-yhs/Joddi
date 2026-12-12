"""Swappable AI Provider abstraction (DeepSeek, Gemini, NVIDIA NIM, and Mock)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

from openai import AsyncOpenAI

from joddi.core.config import Settings, get_settings
from joddi.core.money import VIENTIANE_TZ


@dataclass(frozen=True)
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]
    extra_content: dict[str, Any] | None = None


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: list[ToolCallRequest] | None = None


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


GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"
NVIDIA_OPENAI_BASE_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_DEFAULT_MODEL = "meta/llama-3.3-70b-instruct"
DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_DEFAULT_MODEL = "deepseek-chat"


class OpenAICompatibleProvider:
    """OpenAI-compatible async adapter supporting DeepSeek and Google Gemini endpoints."""

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float = 30.0) -> None:
        self._model = model
        self._base_url = base_url
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=1,
        )

    async def aclose(self) -> None:
        """Close the underlying AsyncOpenAI HTTP transport pool."""
        await self._client.close()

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
            if msg.tool_calls:
                serialized_calls: list[dict[str, Any]] = []
                for tc in msg.tool_calls:
                    tc_dict: dict[str, Any] = {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments, separators=(",", ":")),
                        },
                    }
                    if tc.extra_content is not None:
                        tc_dict["extra_content"] = tc.extra_content
                    serialized_calls.append(tc_dict)
                entry["tool_calls"] = serialized_calls
                if not msg.content:
                    entry["content"] = ""
            formatted_messages.append(entry)

        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": formatted_messages,
            "temperature": 0.2,
            "max_tokens": 1024,
        }
        if tools:
            kwargs["tools"] = tools

        completion = await self._client.chat.completions.create(**kwargs)
        if not completion.choices:
            return AIProviderResponse(
                content="",
                tool_calls=[],
                model=completion.model or self._model,
            )
        choice = completion.choices[0].message

        parsed_tool_calls: list[ToolCallRequest] = []
        if choice.tool_calls:
            for tc in choice.tool_calls:
                raw_args = tc.function.arguments or "{}"
                if isinstance(raw_args, str):
                    try:
                        args_dict: Any = json.loads(raw_args)
                    except json.JSONDecodeError:
                        args_dict = {"__malformed_json__": raw_args[:200]}
                else:
                    args_dict = {}
                tc_dumped = tc.model_dump(exclude_none=True)
                raw_extra = tc_dumped.get("extra_content")
                extra_content = raw_extra if isinstance(raw_extra, dict) else None
                parsed_tool_calls.append(
                    ToolCallRequest(
                        id=tc.id or f"call_{uuid4().hex[:12]}",
                        name=tc.function.name,
                        arguments=args_dict if isinstance(args_dict, dict) else {},
                        extra_content=extra_content,
                    )
                )

        return AIProviderResponse(
            content=choice.content or "",
            tool_calls=parsed_tool_calls,
            model=completion.model or self._model,
        )


# Backward-compatible aliases
DeepSeekProvider = OpenAICompatibleProvider
GeminiProvider = OpenAICompatibleProvider
NvidiaProvider = OpenAICompatibleProvider


def _contains_thai(text: str) -> bool:
    return any("\u0e00" <= ch <= "\u0e7f" for ch in text)


class MockAIProvider:
    """Deterministic zero-cost AI provider supporting full EN/TH tool-calling for tests & CI."""

    async def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> AIProviderResponse:
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        is_thai = _contains_thai(last_user)

        # Preserve lightweight smoke behavior when called without tool definitions
        if not tools:
            if is_thai:
                reply = "[Mock AI] ระบบผู้ช่วยการเงินจำลองพร้อมใช้งาน (โหมดทดสอบ)"
            else:
                reply = "[Mock AI] Simulated finance assistant is ready (test mode)."
            return AIProviderResponse(content=reply, tool_calls=[], model="mock-joddi-v1")

        # Collect tool outputs from the current turn (after the latest user message)
        latest_user_idx = max(
            (i for i, m in enumerate(messages) if m.role == "user"),
            default=-1,
        )
        turn_tool_msgs = [m for m in messages[latest_user_idx + 1 :] if m.role == "tool"]

        if not turn_tool_msgs:
            planned_calls = self._plan_tool_calls(last_user)
            if planned_calls:
                return AIProviderResponse(
                    content="",
                    tool_calls=planned_calls,
                    model="mock-joddi-v1",
                )
            if is_thai:
                reply = (
                    "ฉันเป็นผู้ช่วยด้านการเงินแบบอ่านอย่างเดียวของ Joddi Lite "
                    "สามารถช่วยตรวจสอบยอดเงินคงเหลือ ประวัติรายการ ค่าใช้จ่ายตามหมวดหมู่ "
                    "และสรุปรายรับ-รายจ่ายของคุณได้ครับ"
                )
            else:
                reply = (
                    "I am Joddi Lite's read-only finance assistant. I can check your "
                    "account balances, transaction history, spending by category, "
                    "period summaries, FX rates, active holds, and scheduled transfers."
                )
            return AIProviderResponse(content=reply, tool_calls=[], model="mock-joddi-v1")

        return AIProviderResponse(
            content=self._summarize_tool_results(turn_tool_msgs, is_thai=is_thai),
            tool_calls=[],
            model="mock-joddi-v1",
        )

    @staticmethod
    def _plan_tool_calls(user_text: str) -> list[ToolCallRequest]:
        lowered = user_text.lower()
        today = datetime.now(VIENTIANE_TZ).date()
        month_start = today.replace(day=1)
        thirty_days_ago = today - timedelta(days=30)

        if any(
            kw in lowered
            for kw in (
                "spending",
                "category",
                "categories",
                "food",
                "ค่าใช้จ่าย",
                "หมวด",
                "อาหาร",
                "ใช้จ่าย",
                "ใช้เงิน",
            )
        ):
            return [
                ToolCallRequest(
                    id=f"call_{uuid4().hex[:12]}",
                    name="get_spending_by_category",
                    arguments={
                        "from_date": month_start.isoformat(),
                        "to_date": today.isoformat(),
                    },
                )
            ]

        if any(
            kw in lowered
            for kw in (
                "summary",
                "income",
                "expense",
                "net",
                "compare",
                "สรุป",
                "รายรับ",
                "รายจ่าย",
                "เทียบ",
            )
        ):
            compare = any(kw in lowered for kw in ("compare", "previous", "เทียบ", "ก่อนหน้า"))
            return [
                ToolCallRequest(
                    id=f"call_{uuid4().hex[:12]}",
                    name="get_period_summary",
                    arguments={
                        "from_date": month_start.isoformat(),
                        "to_date": today.isoformat(),
                        "compare_previous_period": compare,
                    },
                )
            ]

        if any(
            kw in lowered for kw in ("history", "transaction", "recent", "รายการ", "ประวัติ", "ล่าสุด")
        ):
            return [
                ToolCallRequest(
                    id=f"call_{uuid4().hex[:12]}",
                    name="get_transaction_history",
                    arguments={
                        "from_date": thirty_days_ago.isoformat(),
                        "to_date": today.isoformat(),
                        "limit": 10,
                    },
                )
            ]

        if any(
            kw in lowered
            for kw in (
                "fx",
                "exchange",
                "currency rate",
                "rate",
                "convert",
                "อัตราแลกเปลี่ยน",
                "แลกเงิน",
            )
        ):
            return [
                ToolCallRequest(
                    id=f"call_{uuid4().hex[:12]}",
                    name="get_fx_rates",
                    arguments={},
                )
            ]

        if any(kw in lowered for kw in ("hold", "held", "frozen fund", "อายัด", "กันวงเงิน", "ยอดกัน")):
            return [
                ToolCallRequest(
                    id=f"call_{uuid4().hex[:12]}",
                    name="get_account_holds",
                    arguments={},
                )
            ]

        if any(
            kw in lowered
            for kw in ("scheduled", "recurring", "auto transfer", "โอนล่วงหน้า", "ตั้งโอน", "ประจำ")
        ):
            return [
                ToolCallRequest(
                    id=f"call_{uuid4().hex[:12]}",
                    name="get_scheduled_transfers",
                    arguments={},
                )
            ]

        if any(
            kw in lowered
            for kw in ("balance", "account", "money", "ยอดเงิน", "คงเหลือ", "บัญชี", "มีเงิน")
        ):
            return [
                ToolCallRequest(
                    id=f"call_{uuid4().hex[:12]}",
                    name="get_account_balances",
                    arguments={},
                )
            ]

        return []

    @staticmethod
    def _summarize_tool_results(tool_msgs: list[ChatMessage], *, is_thai: bool) -> str:
        sections: list[str] = []
        for msg in tool_msgs:
            try:
                data = json.loads(msg.content)
            except json.JSONDecodeError:
                continue
            tool_name = msg.name or ""

            if tool_name == "get_account_balances":
                totals: dict[str, str] = data.get("totals_by_currency", {})
                if not totals:
                    sections.append(
                        "คุณยังไม่มีบัญชีที่เปิดใช้งานครับ"
                        if is_thai
                        else "You do not have any open accounts yet."
                    )
                else:
                    parts = [f"{amount} {ccy}" for ccy, amount in totals.items()]
                    joined = ", ".join(parts)
                    sections.append(
                        f"ยอดเงินคงเหลือรวมของคุณคือ {joined} ครับ"
                        if is_thai
                        else f"Your total account balances are {joined}."
                    )

            elif tool_name == "get_spending_by_category":
                by_ccy: dict[str, Any] = data.get("spending_by_currency", {})
                if not by_ccy:
                    sections.append(
                        "ไม่พบรายการใช้จ่ายในช่วงเวลาดังกล่าวครับ"
                        if is_thai
                        else "No spending transactions were found for this period."
                    )
                else:
                    lines: list[str] = []
                    for ccy, info in by_ccy.items():
                        total_spent = info.get("total_spent", "0")
                        cats = info.get("categories", [])
                        cat_parts = [f"{c['category']}: {c['total_spent']} {ccy}" for c in cats]
                        detail = "; ".join(cat_parts)
                        if is_thai:
                            lines.append(f"ยอดใช้จ่ายรวม {total_spent} {ccy} ({detail})")
                        else:
                            lines.append(f"Total spending: {total_spent} {ccy} ({detail})")
                    sections.append("\n".join(lines))

            elif tool_name == "get_period_summary":
                summaries: dict[str, Any] = data.get("summary_by_currency", {})
                if not summaries:
                    sections.append(
                        "ไม่พบความเคลื่อนไหวในช่วงเวลาดังกล่าวครับ"
                        if is_thai
                        else "No completed activity was found for this period."
                    )
                else:
                    lines = []
                    for ccy, info in summaries.items():
                        inc = info.get("total_income", "0")
                        exp = info.get("total_expenses", "0")
                        net = info.get("net_cashflow", "0")
                        if is_thai:
                            lines.append(
                                f"สรุปสกุล {ccy}: รายรับ {inc} {ccy}, "
                                f"รายจ่าย {exp} {ccy}, สุทธิ {net} {ccy}"
                            )
                        else:
                            lines.append(
                                f"{ccy} summary: income {inc} {ccy}, expenses {exp} {ccy}, "
                                f"net {net} {ccy}."
                            )
                    sections.append("\n".join(lines))

            elif tool_name == "get_transaction_history":
                txns: list[dict[str, Any]] = data.get("transactions", [])
                count = len(txns)
                if count == 0:
                    sections.append(
                        "ไม่พบประวัติรายการในช่วงเวลาดังกล่าวครับ"
                        if is_thai
                        else "No transactions were found in this period."
                    )
                else:
                    latest = txns[0]
                    if is_thai:
                        sections.append(
                            f"พบรายการทั้งหมด {count} รายการ ล่าสุดคือ {latest['type']} "
                            f"จำนวน {latest['amount']} {latest['currency_code']} "
                            f"({latest['category']}) ครับ"
                        )
                    else:
                        sections.append(
                            f"Found {count} transaction(s). Most recent: {latest['type']} "
                            f"of {latest['amount']} {latest['currency_code']} "
                            f"({latest['category']})."
                        )

            elif tool_name == "get_fx_rates":
                if "effective_rate" in data:
                    sections.append(
                        f"อัตราแลกเปลี่ยน {data['from_currency']}->{data['to_currency']} "
                        f"คือ {data['effective_rate']} ({data['source_amount']} "
                        f"{data['from_currency']} = {data['destination_amount']} "
                        f"{data['to_currency']}) ครับ"
                        if is_thai
                        else f"FX quote {data['from_currency']}->{data['to_currency']}: "
                        f"rate {data['effective_rate']} ({data['source_amount']} "
                        f"{data['from_currency']} = {data['destination_amount']} "
                        f"{data['to_currency']})."
                    )
                else:
                    rates: list[dict[str, Any]] = data.get("rates", [])
                    if not rates:
                        sections.append(
                            "ไม่พบอัตราแลกเปลี่ยนที่เปิดใช้งานครับ"
                            if is_thai
                            else "No active FX rates configured."
                        )
                    else:
                        top = ", ".join(
                            f"{r['base_currency']}/{r['quote_currency']}={r['rate']}"
                            for r in rates[:6]
                        )
                        sections.append(
                            f"อัตราแลกเปลี่ยนปัจจุบัน: {top} ครับ"
                            if is_thai
                            else f"Active FX rates: {top}."
                        )

            elif tool_name == "get_account_holds":
                accts: list[dict[str, Any]] = data.get("accounts", [])
                active_parts = [
                    f"{a['account_number_masked']}: {a['held_balance']} {a['currency_code']}"
                    for a in accts
                    if float(a.get("held_balance", "0") or 0) > 0
                ]
                if not active_parts:
                    sections.append(
                        "ไม่มียอดเงินที่ถูกกันวงเงินไว้ในขณะนี้ครับ"
                        if is_thai
                        else "You currently have no active holds on any account."
                    )
                else:
                    joined = ", ".join(active_parts)
                    sections.append(
                        f"ยอดเงินที่ถูกกันวงเงินไว้: {joined} ครับ"
                        if is_thai
                        else f"Active held balances: {joined}."
                    )

            elif tool_name == "get_scheduled_transfers":
                scheds: list[dict[str, Any]] = data.get("scheduled_transfers", [])
                if not scheds:
                    sections.append(
                        "คุณยังไม่มีรายการตั้งโอนล่วงหน้าครับ"
                        if is_thai
                        else "You have no scheduled transfers configured."
                    )
                else:
                    first = scheds[0]
                    sections.append(
                        f"พบรายการตั้งโอนทั้งหมด {len(scheds)} รายการ "
                        f"({first['schedule_type']}, {first['amount']} "
                        f"{first['currency_code']}, สถานะ {first['status']}) ครับ"
                        if is_thai
                        else f"Found {len(scheds)} scheduled transfer(s). Latest: "
                        f"{first['schedule_type']} of {first['amount']} "
                        f"{first['currency_code']} ({first['status']})."
                    )

        if not sections:
            return (
                "ไม่สามารถสรุปข้อมูลจากเครื่องมือได้ครับ"
                if is_thai
                else "Unable to summarize the returned financial data."
            )
        return "\n".join(sections)


_cached_default_provider: AIProvider | None = None
_cached_default_key: tuple[str, str, str, str, float] | None = None


def _build_ai_provider(cfg: Settings) -> AIProvider:
    if cfg.ai_provider == "deepseek":
        if not cfg.ai_api_key:
            raise ValueError("AI_API_KEY must be set when AI_PROVIDER=deepseek")
        return DeepSeekProvider(
            api_key=cfg.ai_api_key,
            base_url=cfg.ai_base_url or DEEPSEEK_DEFAULT_BASE_URL,
            model=cfg.ai_model or DEEPSEEK_DEFAULT_MODEL,
            timeout=cfg.ai_timeout_seconds,
        )
    if cfg.ai_provider == "gemini":
        if not cfg.ai_api_key:
            raise ValueError("AI_API_KEY must be set when AI_PROVIDER=gemini")
        base_url = (
            GEMINI_OPENAI_BASE_URL
            if (not cfg.ai_base_url or cfg.ai_base_url == DEEPSEEK_DEFAULT_BASE_URL)
            else cfg.ai_base_url
        )
        model = (
            GEMINI_DEFAULT_MODEL
            if (not cfg.ai_model or cfg.ai_model == DEEPSEEK_DEFAULT_MODEL)
            else cfg.ai_model
        )
        return GeminiProvider(
            api_key=cfg.ai_api_key,
            base_url=base_url,
            model=model,
            timeout=cfg.ai_timeout_seconds,
        )
    if cfg.ai_provider == "nvidia":
        if not cfg.ai_api_key:
            raise ValueError("AI_API_KEY must be set when AI_PROVIDER=nvidia")
        base_url = (
            NVIDIA_OPENAI_BASE_URL
            if (
                not cfg.ai_base_url
                or cfg.ai_base_url in (DEEPSEEK_DEFAULT_BASE_URL, GEMINI_OPENAI_BASE_URL)
            )
            else cfg.ai_base_url
        )
        model = (
            NVIDIA_DEFAULT_MODEL
            if (not cfg.ai_model or cfg.ai_model in (DEEPSEEK_DEFAULT_MODEL, GEMINI_DEFAULT_MODEL))
            else cfg.ai_model
        )
        return NvidiaProvider(
            api_key=cfg.ai_api_key,
            base_url=base_url,
            model=model,
            timeout=cfg.ai_timeout_seconds,
        )
    return MockAIProvider()


def get_ai_provider(settings: Settings | None = None) -> AIProvider:
    """Instantiate or return cached AI provider (DeepSeek, Gemini, NVIDIA, or Mock)."""
    global _cached_default_provider, _cached_default_key
    if settings is not None:
        return _build_ai_provider(settings)

    cfg = get_settings()
    cache_key = (
        cfg.ai_provider,
        cfg.ai_api_key,
        cfg.ai_base_url,
        cfg.ai_model,
        cfg.ai_timeout_seconds,
    )
    if _cached_default_provider is None or _cached_default_key != cache_key:
        _cached_default_provider = _build_ai_provider(cfg)
        _cached_default_key = cache_key
    return _cached_default_provider


async def close_ai_provider() -> None:
    """Close and clear the cached default AI provider during application shutdown."""
    global _cached_default_provider, _cached_default_key
    if isinstance(_cached_default_provider, OpenAICompatibleProvider):
        await _cached_default_provider.aclose()
    _cached_default_provider = None
    _cached_default_key = None
