"""Deterministic numeric claim validation and safe fallback builder (FR-AI-004)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from joddi.core.enums import AIToolOutcome, LanguageCode
from joddi.modules.ai.tools import ExecutedToolResult

ValidationStatus = Literal["VERIFIED", "FALLBACK", "NOT_APPLICABLE"]

_STRIP_NON_MONETARY_RE = re.compile(
    r"(?:\b\d{4}-\d{2}-\d{2}\b|\*{2,}\d{4}\b|"
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b)"
)

# Currency symbol/code before number OR number before currency code/Thai currency word
_CURRENCY_PREFIX_RE = re.compile(
    r"(?:THB|USD|LAK|฿|\$|₭)\s*(-?\d{1,3}(?:,\d{3})*(?:\.\d{1,4})?|-?\d+(?:\.\d{1,4})?)",
    re.IGNORECASE,
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"(-?\d{1,3}(?:,\d{3})*(?:\.\d{1,4})?|-?\d+(?:\.\d{1,4})?)\s*"
    r"(?:(?:THB|USD|LAK)(?![A-Za-z])|฿|\$|₭|บาท|ดอลลาร์|กีบ)",
    re.IGNORECASE,
)
# Comma-grouped numbers or explicit 2-decimal numbers (e.g. 4,250.00 or 125.50)
_FORMATTED_AMOUNT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(-?\d{1,3}(?:,\d{3})+(?:\.\d{1,4})?|-?\d+\.\d{2})(?![A-Za-z0-9_%])"
)
_PLAIN_DECIMAL_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


@dataclass(frozen=True)
class NumericValidationResult:
    valid: bool
    status: ValidationStatus
    mismatched_values: list[str] = field(default_factory=list)


def _canonical_decimal(raw: str) -> Decimal | None:
    cleaned = raw.replace(",", "").strip()
    if not _PLAIN_DECIMAL_RE.match(cleaned):
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    # Normalize representation so Decimal("500.00") == Decimal("500")
    return value + Decimal("0")


def _walk_numbers(obj: Any, sink: set[Decimal]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, int):
        val = Decimal(obj)
        sink.add(val)
        sink.add(abs(val))
        return
    if isinstance(obj, str):
        parsed = _canonical_decimal(obj)
        if parsed is not None:
            sink.add(parsed)
            sink.add(abs(parsed))
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            # Skip date/id strings; walk all remaining fields
            if str(k) in {
                "id",
                "account_id",
                "from_date",
                "to_date",
                "created_at",
                "expires_at",
                "next_run_at",
                "effective_at",
                "memo",
                "reason",
                "description",
            }:
                continue
            _walk_numbers(v, sink)
        return
    if isinstance(obj, list):
        for item in obj:
            _walk_numbers(item, sink)


def collect_allowed_numbers(tool_results: Sequence[ExecutedToolResult]) -> set[Decimal]:
    """Collect all canonical Decimal numbers present in successful tool outputs."""
    allowed: set[Decimal] = set()
    for res in tool_results:
        if res.outcome == AIToolOutcome.SUCCESS:
            _walk_numbers(res.payload, allowed)
    return allowed


def extract_monetary_claims(text: str) -> list[Decimal]:
    """Extract all monetary figures mentioned in an AI response draft."""
    scrubbed = _STRIP_NON_MONETARY_RE.sub(" ", text)
    claims: list[Decimal] = []
    for pattern in (_CURRENCY_PREFIX_RE, _CURRENCY_SUFFIX_RE, _FORMATTED_AMOUNT_RE):
        for match in pattern.finditer(scrubbed):
            parsed = _canonical_decimal(match.group(1))
            if parsed is not None:
                claims.append(parsed)
    return claims


def validate_numeric_claims(
    text: str,
    tool_results: Sequence[ExecutedToolResult],
) -> NumericValidationResult:
    """Verify every monetary claim in text matches a backend tool output from the same turn."""
    claims = extract_monetary_claims(text)
    successful_tools = [r for r in tool_results if r.outcome == AIToolOutcome.SUCCESS]

    if not successful_tools:
        if claims:
            return NumericValidationResult(
                valid=False,
                status="FALLBACK",
                mismatched_values=[str(c) for c in claims],
            )
        return NumericValidationResult(valid=True, status="NOT_APPLICABLE")

    allowed = collect_allowed_numbers(successful_tools)
    mismatched = [str(c) for c in claims if c not in allowed and abs(c) not in allowed]
    if mismatched:
        return NumericValidationResult(
            valid=False,
            status="FALLBACK",
            mismatched_values=mismatched,
        )
    return NumericValidationResult(valid=True, status="VERIFIED")


def build_safe_fallback_response(
    language: LanguageCode,
    tool_results: Sequence[ExecutedToolResult],
) -> str:
    """Build deterministic fallback displaying verified raw tool data (FR-AI-004)."""
    successful = [r for r in tool_results if r.outcome == AIToolOutcome.SUCCESS]
    if not successful:
        if language == LanguageCode.TH:
            return (
                "ไม่สามารถยืนยันความถูกต้องของตัวเลขได้ในขณะนี้ "
                "กรุณาลองถามใหม่อีกครั้งเพื่อให้ระบบดึงข้อมูลจริงจากบัญชีของคุณครับ"
            )
        return (
            "I could not verify the numeric figures in the generated answer. "
            "Please try asking again so I can fetch verified data from your accounts."
        )

    header = (
        "ข้อมูลที่ผ่านการตรวจสอบโดยตรงจากระบบ Joddi Lite (Simulated):"
        if language == LanguageCode.TH
        else "Verified data directly from Joddi Lite (Simulated):"
    )
    blocks: list[str] = [header]
    for res in successful:
        formatted_json = json.dumps(res.payload, ensure_ascii=False, indent=2)
        blocks.append(f"[{res.tool_name}]\n{formatted_json}")
    return "\n\n".join(blocks)
