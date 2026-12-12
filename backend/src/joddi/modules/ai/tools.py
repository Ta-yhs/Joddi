"""Four strictly read-only AI tools backed by authorized services & exact Decimal math."""

from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import (
    AIToolOutcome,
    AuditResult,
    CurrencyCode,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
)
from joddi.core.errors import AppError
from joddi.core.money import format_monetary_amount, vientiane_date_range_to_utc
from joddi.core.security import mask_account_number
from joddi.modules.accounts.models import Account
from joddi.modules.accounts.service import AccountService
from joddi.modules.ai.models import AIToolCall
from joddi.modules.ai.prompts import sanitize_untrusted_memo
from joddi.modules.audit.service import AuditService
from joddi.modules.fx.service import FxService
from joddi.modules.holds_fees.service import AccountHoldService
from joddi.modules.identity.models import User
from joddi.modules.scheduled.service import ScheduledTransferService
from joddi.modules.transactions.models import Transaction
from joddi.modules.transactions.service import TransactionService

MAX_DATE_RANGE_DAYS = 366
ALLOWED_TOOL_NAMES = frozenset(
    {
        "get_account_balances",
        "get_transaction_history",
        "get_spending_by_category",
        "get_period_summary",
        "get_fx_rates",
        "get_account_holds",
        "get_scheduled_transfers",
    }
)
_FORBIDDEN_IDENTITY_KEYS = frozenset({"user_id", "owner_id", "customer_id", "actor_id"})


def _validate_date_window(from_date: date | None, to_date: date | None) -> None:
    if from_date is not None and to_date is not None:
        if from_date > to_date:
            raise ValueError("from_date must be on or before to_date.")
        if (to_date - from_date).days > MAX_DATE_RANGE_DAYS:
            raise ValueError(f"Date range cannot exceed {MAX_DATE_RANGE_DAYS} days (12 months).")


class GetAccountBalancesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency_code: CurrencyCode | None = None


class GetTransactionHistoryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: UUID | None = None
    from_date: date | None = None
    to_date: date | None = None
    type: TransactionType | None = None
    category: TransactionCategory | None = None
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def check_dates(self) -> GetTransactionHistoryArgs:
        _validate_date_window(self.from_date, self.to_date)
        return self


class GetSpendingByCategoryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_date: date
    to_date: date
    currency_code: CurrencyCode | None = None
    account_id: UUID | None = None

    @model_validator(mode="after")
    def check_dates(self) -> GetSpendingByCategoryArgs:
        _validate_date_window(self.from_date, self.to_date)
        return self


class GetPeriodSummaryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_date: date
    to_date: date
    compare_previous_period: bool = False
    currency_code: CurrencyCode | None = None

    @model_validator(mode="after")
    def check_dates(self) -> GetPeriodSummaryArgs:
        _validate_date_window(self.from_date, self.to_date)
        return self


class GetFxRatesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_currency: CurrencyCode | None = None
    to_currency: CurrencyCode | None = None
    amount: str | None = Field(default=None, min_length=1, max_length=32)


class GetAccountHoldsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: UUID | None = None


class GetScheduledTransfersArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ACTIVE", "PAUSED", "COMPLETED", "CANCELLED"] | None = None


OPENAI_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_account_balances",
            "description": (
                "Get the authenticated customer's account balances (masked account numbers) "
                "and totals grouped per currency."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "currency_code": {
                        "type": "string",
                        "enum": ["LAK", "USD", "THB"],
                        "description": "Optional currency filter.",
                    }
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_transaction_history",
            "description": (
                "Get the authenticated customer's transaction history (max 100 rows, "
                "max 12-month date range)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "account_id": {"type": "string", "format": "uuid"},
                    "from_date": {"type": "string", "format": "date"},
                    "to_date": {"type": "string", "format": "date"},
                    "type": {
                        "type": "string",
                        "enum": [
                            "DEPOSIT",
                            "WITHDRAWAL",
                            "TRANSFER",
                            "REVERSAL",
                            "FEE",
                            "INTEREST",
                        ],
                    },
                    "category": {
                        "type": "string",
                        "enum": [
                            "FOOD",
                            "TRANSPORT",
                            "SHOPPING",
                            "BILLS",
                            "SALARY",
                            "TRANSFER",
                            "OTHER",
                        ],
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_spending_by_category",
            "description": (
                "Compute deterministic spending totals grouped by category per currency "
                "(excluding internal transfers between the customer's own accounts). "
                "Max 12-month date range."
            ),
            "parameters": {
                "type": "object",
                "required": ["from_date", "to_date"],
                "properties": {
                    "from_date": {"type": "string", "format": "date"},
                    "to_date": {"type": "string", "format": "date"},
                    "currency_code": {"type": "string", "enum": ["LAK", "USD", "THB"]},
                    "account_id": {"type": "string", "format": "uuid"},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_period_summary",
            "description": (
                "Compute deterministic total income, total expenses, net cashflow, and "
                "optional previous-period comparison per currency. Max 12-month range."
            ),
            "parameters": {
                "type": "object",
                "required": ["from_date", "to_date"],
                "properties": {
                    "from_date": {"type": "string", "format": "date"},
                    "to_date": {"type": "string", "format": "date"},
                    "compare_previous_period": {"type": "boolean", "default": False},
                    "currency_code": {"type": "string", "enum": ["LAK", "USD", "THB"]},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_fx_rates",
            "description": (
                "List active FX exchange rates (LAK, USD, THB) or compute a deterministic "
                "conversion quote when from_currency, to_currency, and amount are provided."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "from_currency": {"type": "string", "enum": ["LAK", "USD", "THB"]},
                    "to_currency": {"type": "string", "enum": ["LAK", "USD", "THB"]},
                    "amount": {"type": "string", "description": "Optional source amount to quote."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_account_holds",
            "description": (
                "Get active and recent holds reserving funds on the authenticated customer's "
                "accounts (masked account numbers, held balance, and hold reasons)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "account_id": {"type": "string", "format": "uuid"},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_scheduled_transfers",
            "description": (
                "List the authenticated customer's scheduled or recurring (ONE_TIME / MONTHLY) "
                "transfers and their next run dates and status."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["ACTIVE", "PAUSED", "COMPLETED", "CANCELLED"],
                    }
                },
                "additionalProperties": False,
            },
        },
    },
]


@dataclass(frozen=True)
class ExecutedToolResult:
    """Structured record of one validated tool execution during an AI chat turn."""

    tool_call_id: str
    tool_name: str
    outcome: AIToolOutcome
    payload: dict[str, Any]
    data_period: dict[str, str] | None
    latency_ms: int
    argument_hash: str
    result_size: int


def _hash_arguments(raw_args: dict[str, Any]) -> str:
    canonical = json.dumps(raw_args, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _format_signed_decimal(value: Decimal, currency: CurrencyCode) -> str:
    if value < 0:
        return f"-{format_monetary_amount(abs(value), currency)}"
    return format_monetary_amount(value, currency)


class AIToolExecutor:
    """Executes the 4 authorized read-only AI tools with strict schema & session scoping."""

    @classmethod
    async def execute(
        cls,
        session: AsyncSession,
        *,
        user: User,
        conversation_id: UUID,
        tool_call_id: str,
        tool_name: str,
        raw_arguments: dict[str, Any],
        request_id: UUID,
        source_ip: str | None,
    ) -> ExecutedToolResult:
        started = time.perf_counter()
        arg_hash = _hash_arguments(raw_arguments)
        data_period: dict[str, str] | None = None
        outcome = AIToolOutcome.SUCCESS
        payload: dict[str, Any]

        try:
            if tool_name not in ALLOWED_TOOL_NAMES:
                outcome = AIToolOutcome.DENIED
                payload = {"error": f"Tool '{tool_name}' is not permitted."}
            elif any(k.lower() in _FORBIDDEN_IDENTITY_KEYS for k in raw_arguments):
                outcome = AIToolOutcome.DENIED
                payload = {
                    "error": (
                        "Identity arguments such as user_id are forbidden; "
                        "queries are strictly scoped to the authenticated customer."
                    )
                }
            elif tool_name == "get_account_balances":
                args_bal = GetAccountBalancesArgs.model_validate(raw_arguments)
                payload = await cls._run_get_account_balances(session, user=user, args=args_bal)
            elif tool_name == "get_transaction_history":
                args_hist = GetTransactionHistoryArgs.model_validate(raw_arguments)
                if args_hist.from_date and args_hist.to_date:
                    data_period = {
                        "from_date": args_hist.from_date.isoformat(),
                        "to_date": args_hist.to_date.isoformat(),
                    }
                payload = await cls._run_get_transaction_history(
                    session,
                    user=user,
                    args=args_hist,
                    request_id=request_id,
                    source_ip=source_ip,
                )
            elif tool_name == "get_spending_by_category":
                args_cat = GetSpendingByCategoryArgs.model_validate(raw_arguments)
                data_period = {
                    "from_date": args_cat.from_date.isoformat(),
                    "to_date": args_cat.to_date.isoformat(),
                }
                payload = await cls._run_get_spending_by_category(
                    session,
                    user=user,
                    args=args_cat,
                    request_id=request_id,
                    source_ip=source_ip,
                )
            elif tool_name == "get_period_summary":
                args_sum = GetPeriodSummaryArgs.model_validate(raw_arguments)
                data_period = {
                    "from_date": args_sum.from_date.isoformat(),
                    "to_date": args_sum.to_date.isoformat(),
                }
                payload = await cls._run_get_period_summary(session, user=user, args=args_sum)
            elif tool_name == "get_fx_rates":
                args_fx = GetFxRatesArgs.model_validate(raw_arguments)
                payload = await cls._run_get_fx_rates(session, args=args_fx)
            elif tool_name == "get_account_holds":
                args_holds = GetAccountHoldsArgs.model_validate(raw_arguments)
                payload = await cls._run_get_account_holds(
                    session,
                    user=user,
                    args=args_holds,
                    request_id=request_id,
                    source_ip=source_ip,
                )
            else:
                args_sched = GetScheduledTransfersArgs.model_validate(raw_arguments)
                payload = await cls._run_get_scheduled_transfers(
                    session, user=user, args=args_sched
                )
        except ValidationError as exc:
            outcome = AIToolOutcome.ERROR
            payload = {"error": "Invalid tool arguments.", "details": exc.errors()}
        except AppError as exc:
            outcome = AIToolOutcome.DENIED if exc.status_code in {403, 404} else AIToolOutcome.ERROR
            payload = {"error": exc.message, "code": exc.code.value}

        latency_ms = max(0, int((time.perf_counter() - started) * 1000))
        serialized = json.dumps(payload, separators=(",", ":"), default=str)
        result_size = len(serialized.encode("utf-8"))

        # Log every tool call in ai_tool_calls and audit_logs (FR-AI-006)
        audit_result = (
            AuditResult.SUCCESS
            if outcome == AIToolOutcome.SUCCESS
            else AuditResult.DENIED
            if outcome == AIToolOutcome.DENIED
            else AuditResult.FAILURE
        )
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="AI_TOOL_CALL",
            target_type="ai_tool",
            target_id=tool_name,
            result=audit_result,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "conversation_id": str(conversation_id),
                "argument_hash": arg_hash,
                "result_size": result_size,
                "latency_ms": latency_ms,
                "outcome": outcome.value,
            },
        )

        return ExecutedToolResult(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            outcome=outcome,
            payload=payload,
            data_period=data_period,
            latency_ms=latency_ms,
            argument_hash=arg_hash,
            result_size=result_size,
        )

    @staticmethod
    def build_tool_call_orm(
        *,
        user_id: UUID,
        conversation_id: UUID,
        message_id: UUID | None,
        result: ExecutedToolResult,
    ) -> AIToolCall:
        return AIToolCall(
            conversation_id=conversation_id,
            message_id=message_id,
            user_id=user_id,
            tool_name=result.tool_name,
            argument_hash=result.argument_hash,
            result_size=result.result_size,
            latency_ms=result.latency_ms,
            outcome=result.outcome.value,
        )

    @staticmethod
    async def _run_get_account_balances(
        session: AsyncSession,
        *,
        user: User,
        args: GetAccountBalancesArgs,
    ) -> dict[str, Any]:
        listing = await AccountService.list_accounts(
            session,
            user=user,
            currency_filter=args.currency_code,
        )
        return {
            "accounts": [
                {
                    "account_id": str(acc.id),
                    "account_number_masked": mask_account_number(acc.account_number),
                    "currency_code": acc.currency_code.value,
                    "status": acc.status.value,
                    "ledger_balance": acc.ledger_balance,
                    "available_balance": acc.available_balance,
                    "held_balance": acc.held_balance,
                }
                for acc in listing.accounts
            ],
            "totals_by_currency": listing.totals_by_currency,
            "simulated": True,
        }

    @staticmethod
    async def _run_get_transaction_history(
        session: AsyncSession,
        *,
        user: User,
        args: GetTransactionHistoryArgs,
        request_id: UUID,
        source_ip: str | None,
    ) -> dict[str, Any]:
        paginated = await TransactionService.list_transactions(
            session,
            user=user,
            request_id=request_id,
            source_ip=source_ip,
            account_id=args.account_id,
            txn_type=args.type,
            category=args.category,
            from_date=args.from_date,
            to_date=args.to_date,
            limit=args.limit,
        )
        return {
            "count": len(paginated.items),
            "has_more": paginated.pagination.has_more,
            "transactions": [
                {
                    "id": str(txn.id),
                    "type": txn.type.value,
                    "status": txn.status.value,
                    "amount": txn.amount,
                    "currency_code": txn.currency_code.value,
                    "category": txn.category.value,
                    "memo": sanitize_untrusted_memo(txn.memo),
                    "created_at": txn.created_at.isoformat(),
                }
                for txn in paginated.items
            ],
        }

    @staticmethod
    async def _run_get_spending_by_category(
        session: AsyncSession,
        *,
        user: User,
        args: GetSpendingByCategoryArgs,
        request_id: UUID,
        source_ip: str | None,
    ) -> dict[str, Any]:
        own_ids = set(
            (await session.execute(select(Account.id).where(Account.user_id == user.id)))
            .scalars()
            .all()
        )
        if args.account_id is not None:
            await AccountService.get_owned_account_or_404(
                session,
                user=user,
                account_id=args.account_id,
                request_id=request_id,
                source_ip=source_ip,
            )
            source_ids = [args.account_id]
        else:
            source_ids = list(own_ids)

        if not source_ids:
            return {
                "from_date": args.from_date.isoformat(),
                "to_date": args.to_date.isoformat(),
                "spending_by_currency": {},
            }

        start_utc, end_utc = vientiane_date_range_to_utc(args.from_date, args.to_date)
        conditions: list[Any] = [
            Transaction.source_account_id.in_(source_ids),
            Transaction.status == TransactionStatus.COMPLETED.value,
            Transaction.type.in_(
                (
                    TransactionType.WITHDRAWAL.value,
                    TransactionType.TRANSFER.value,
                    TransactionType.FEE.value,
                )
            ),
        ]
        if start_utc is not None:
            conditions.append(Transaction.created_at >= start_utc)
        if end_utc is not None:
            conditions.append(Transaction.created_at < end_utc)
        if args.currency_code is not None:
            conditions.append(Transaction.currency_code == args.currency_code.value)

        txns = list((await session.execute(select(Transaction).where(and_(*conditions)))).scalars())

        # Exclude internal transfers between customer's own accounts (FR-AI-002)
        records = [
            {
                "currency_code": txn.currency_code,
                "category": txn.category,
                "amount": txn.amount,
            }
            for txn in txns
            if not (
                txn.type == TransactionType.TRANSFER.value
                and txn.destination_account_id is not None
                and txn.destination_account_id in own_ids
            )
        ]

        if not records:
            return {
                "from_date": args.from_date.isoformat(),
                "to_date": args.to_date.isoformat(),
                "spending_by_currency": {},
            }

        # Deterministic Python Decimal aggregation (no floats)
        grouped: dict[str, dict[str, list[Decimal]]] = defaultdict(lambda: defaultdict(list))
        for rec in records:
            grouped[str(rec["currency_code"])][str(rec["category"])].append(
                Decimal(str(rec["amount"]))
            )

        spending_by_currency: dict[str, Any] = {}
        for ccy_str in sorted(grouped):
            ccy = CurrencyCode(ccy_str)
            cat_map = grouped[ccy_str]
            ccy_total: Decimal = sum(
                (amt for amts in cat_map.values() for amt in amts), Decimal("0")
            )
            total_txn_count = sum(len(amts) for amts in cat_map.values())
            cat_entries: list[dict[str, Any]] = []
            for cat_str in sorted(cat_map):
                cat_amounts = cat_map[cat_str]
                cat_sum: Decimal = sum(cat_amounts, Decimal("0"))
                pct = (
                    ((cat_sum / ccy_total) * Decimal("100")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    if ccy_total > 0
                    else Decimal("0.00")
                )
                cat_entries.append(
                    {
                        "category": cat_str,
                        "total_spent": format_monetary_amount(cat_sum, ccy),
                        "transaction_count": len(cat_amounts),
                        "share_percent": format(pct, ".2f"),
                    }
                )
            cat_entries.sort(key=lambda item: Decimal(item["total_spent"]), reverse=True)
            spending_by_currency[ccy.value] = {
                "total_spent": format_monetary_amount(ccy_total, ccy),
                "transaction_count": total_txn_count,
                "categories": cat_entries,
            }

        return {
            "from_date": args.from_date.isoformat(),
            "to_date": args.to_date.isoformat(),
            "spending_by_currency": spending_by_currency,
        }

    @classmethod
    async def _compute_window_totals(
        cls,
        session: AsyncSession,
        *,
        own_ids: set[UUID],
        from_date: date,
        to_date: date,
        currency_code: CurrencyCode | None,
    ) -> dict[CurrencyCode, dict[str, Decimal | int]]:
        if not own_ids:
            return {}
        start_utc, end_utc = vientiane_date_range_to_utc(from_date, to_date)
        conditions: list[Any] = [
            or_(
                Transaction.source_account_id.in_(own_ids),
                Transaction.destination_account_id.in_(own_ids),
            ),
            Transaction.status == TransactionStatus.COMPLETED.value,
            Transaction.type.in_(
                (
                    TransactionType.DEPOSIT.value,
                    TransactionType.WITHDRAWAL.value,
                    TransactionType.TRANSFER.value,
                    TransactionType.FEE.value,
                    TransactionType.INTEREST.value,
                )
            ),
        ]
        if start_utc is not None:
            conditions.append(Transaction.created_at >= start_utc)
        if end_utc is not None:
            conditions.append(Transaction.created_at < end_utc)
        if currency_code is not None:
            conditions.append(
                or_(
                    Transaction.currency_code == currency_code.value,
                    Transaction.destination_currency_code == currency_code.value,
                )
            )

        txns = list((await session.execute(select(Transaction).where(and_(*conditions)))).scalars())
        buckets: dict[CurrencyCode, dict[str, Decimal | int]] = defaultdict(
            lambda: {
                "income": Decimal("0"),
                "expenses": Decimal("0"),
                "count": 0,
            }
        )

        for txn in txns:
            src_own = txn.source_account_id in own_ids if txn.source_account_id else False
            dst_own = txn.destination_account_id in own_ids if txn.destination_account_id else False
            # Exclude internal own-account transfers from income/expenses
            if txn.type == TransactionType.TRANSFER.value and src_own and dst_own:
                continue

            if txn.type in (TransactionType.DEPOSIT.value, TransactionType.INTEREST.value):
                ccy = CurrencyCode(txn.currency_code)
                if currency_code is not None and ccy != currency_code:
                    continue
                bucket = buckets[ccy]
                bucket["income"] = Decimal(bucket["income"]) + txn.amount
                bucket["count"] = int(bucket["count"]) + 1
            elif txn.type == TransactionType.TRANSFER.value and dst_own and not src_own:
                ccy = CurrencyCode(txn.destination_currency_code or txn.currency_code)
                if currency_code is not None and ccy != currency_code:
                    continue
                credit_amt = (
                    txn.destination_amount if txn.destination_amount is not None else txn.amount
                )
                bucket = buckets[ccy]
                bucket["income"] = Decimal(bucket["income"]) + credit_amt
                bucket["count"] = int(bucket["count"]) + 1
            elif txn.type in (TransactionType.WITHDRAWAL.value, TransactionType.FEE.value) or (
                txn.type == TransactionType.TRANSFER.value and src_own and not dst_own
            ):
                ccy = CurrencyCode(txn.currency_code)
                if currency_code is not None and ccy != currency_code:
                    continue
                bucket = buckets[ccy]
                bucket["expenses"] = Decimal(bucket["expenses"]) + txn.amount
                bucket["count"] = int(bucket["count"]) + 1

        return buckets

    @classmethod
    async def _run_get_period_summary(
        cls,
        session: AsyncSession,
        *,
        user: User,
        args: GetPeriodSummaryArgs,
    ) -> dict[str, Any]:
        own_ids = set(
            (await session.execute(select(Account.id).where(Account.user_id == user.id)))
            .scalars()
            .all()
        )
        current_totals = await cls._compute_window_totals(
            session,
            own_ids=own_ids,
            from_date=args.from_date,
            to_date=args.to_date,
            currency_code=args.currency_code,
        )

        prev_totals: dict[CurrencyCode, dict[str, Decimal | int]] = {}
        prev_period_meta: dict[str, str] | None = None
        if args.compare_previous_period:
            span_days = (args.to_date - args.from_date).days
            prev_to = args.from_date - timedelta(days=1)
            prev_from = prev_to - timedelta(days=span_days)
            prev_period_meta = {
                "from_date": prev_from.isoformat(),
                "to_date": prev_to.isoformat(),
            }
            prev_totals = await cls._compute_window_totals(
                session,
                own_ids=own_ids,
                from_date=prev_from,
                to_date=prev_to,
                currency_code=args.currency_code,
            )

        all_ccys = sorted(set(current_totals) | set(prev_totals), key=lambda c: c.value)
        summary_by_currency: dict[str, Any] = {}
        for ccy in all_ccys:
            cur = current_totals.get(
                ccy, {"income": Decimal("0"), "expenses": Decimal("0"), "count": 0}
            )
            cur_inc = Decimal(cur["income"])
            cur_exp = Decimal(cur["expenses"])
            cur_net = cur_inc - cur_exp
            entry: dict[str, Any] = {
                "total_income": format_monetary_amount(cur_inc, ccy),
                "total_expenses": format_monetary_amount(cur_exp, ccy),
                "net_cashflow": _format_signed_decimal(cur_net, ccy),
                "transaction_count": int(cur["count"]),
            }
            if args.compare_previous_period:
                prv = prev_totals.get(
                    ccy, {"income": Decimal("0"), "expenses": Decimal("0"), "count": 0}
                )
                prv_inc = Decimal(prv["income"])
                prv_exp = Decimal(prv["expenses"])
                prv_net = prv_inc - prv_exp
                entry["previous_period"] = {
                    "total_income": format_monetary_amount(prv_inc, ccy),
                    "total_expenses": format_monetary_amount(prv_exp, ccy),
                    "net_cashflow": _format_signed_decimal(prv_net, ccy),
                    "income_delta": _format_signed_decimal(cur_inc - prv_inc, ccy),
                    "expenses_delta": _format_signed_decimal(cur_exp - prv_exp, ccy),
                    "net_delta": _format_signed_decimal(cur_net - prv_net, ccy),
                }
            summary_by_currency[ccy.value] = entry

        result: dict[str, Any] = {
            "from_date": args.from_date.isoformat(),
            "to_date": args.to_date.isoformat(),
            "summary_by_currency": summary_by_currency,
        }
        if prev_period_meta is not None:
            result["previous_period"] = prev_period_meta
        return result

    @staticmethod
    async def _run_get_fx_rates(
        session: AsyncSession,
        *,
        args: GetFxRatesArgs,
    ) -> dict[str, Any]:
        if (
            args.from_currency is not None
            and args.to_currency is not None
            and args.amount is not None
        ):
            quote = await FxService.quote_from_raw(
                session,
                from_currency=args.from_currency,
                to_currency=args.to_currency,
                raw_amount=args.amount,
            )
            return {
                "from_currency": quote.from_currency.value,
                "to_currency": quote.to_currency.value,
                "source_amount": format_monetary_amount(quote.source_amount, quote.from_currency),
                "destination_amount": format_monetary_amount(
                    quote.destination_amount, quote.to_currency
                ),
                "mid_rate": format(quote.mid_rate.normalize(), "f"),
                "effective_rate": format(quote.effective_rate.normalize(), "f"),
                "spread_bps": quote.spread_bps,
            }

        rates = await FxService.list_active_rates(session)
        filtered = [
            r
            for r in rates
            if (args.from_currency is None or r.base_currency == args.from_currency.value)
            and (args.to_currency is None or r.quote_currency == args.to_currency.value)
        ]
        return {
            "rates": [
                {
                    "base_currency": r.base_currency,
                    "quote_currency": r.quote_currency,
                    "rate": format(r.rate.normalize(), "f"),
                    "spread_bps": r.spread_bps,
                    "effective_at": r.effective_at.isoformat(),
                }
                for r in filtered
            ]
        }

    @staticmethod
    async def _run_get_account_holds(
        session: AsyncSession,
        *,
        user: User,
        args: GetAccountHoldsArgs,
        request_id: UUID,
        source_ip: str | None,
    ) -> dict[str, Any]:
        if args.account_id is not None:
            acc = await AccountService.get_owned_account_or_404(
                session,
                user=user,
                account_id=args.account_id,
                request_id=request_id,
                source_ip=source_ip,
            )
            accounts = [acc]
        else:
            accounts = list(
                (
                    await session.execute(
                        select(Account)
                        .where(Account.user_id == user.id)
                        .order_by(Account.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )

        out_accounts: list[dict[str, Any]] = []
        for acc in accounts:
            holds, held = await AccountHoldService.list_holds_for_account(
                session, account_id=acc.id
            )
            ccy = CurrencyCode(acc.currency_code)
            out_accounts.append(
                {
                    "account_id": str(acc.id),
                    "account_number_masked": mask_account_number(acc.account_number),
                    "currency_code": ccy.value,
                    "held_balance": format_monetary_amount(held, ccy),
                    "holds": [
                        {
                            "id": str(h.id),
                            "amount": format_monetary_amount(h.amount, ccy),
                            "status": h.status,
                            "reason": sanitize_untrusted_memo(h.reason),
                            "expires_at": h.expires_at.isoformat() if h.expires_at else None,
                            "created_at": h.created_at.isoformat(),
                        }
                        for h in holds[:20]
                    ],
                }
            )
        return {"accounts": out_accounts}

    @staticmethod
    async def _run_get_scheduled_transfers(
        session: AsyncSession,
        *,
        user: User,
        args: GetScheduledTransfersArgs,
    ) -> dict[str, Any]:
        items = await ScheduledTransferService.list_scheduled_transfers(session, user=user)
        serialized: list[dict[str, Any]] = []
        for sched, _runs in items:
            if args.status is not None and sched.status != args.status:
                continue
            ccy = CurrencyCode(sched.currency_code)
            serialized.append(
                {
                    "id": str(sched.id),
                    "destination_account_masked": mask_account_number(
                        sched.destination_account_number
                    ),
                    "amount": format_monetary_amount(sched.amount, ccy),
                    "currency_code": ccy.value,
                    "category": sched.category,
                    "schedule_type": sched.schedule_type,
                    "day_of_month": sched.day_of_month,
                    "status": sched.status,
                    "next_run_at": sched.next_run_at.isoformat(),
                    "description": sanitize_untrusted_memo(sched.description),
                }
            )
        return {"count": len(serialized), "scheduled_transfers": serialized[:50]}
