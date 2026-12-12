"""FastAPI router for /api/v1/transactions endpoints."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.enums import (
    CurrencyCode,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
)
from joddi.core.rate_limit import enforce_rate_limit, rate_limit_dependency
from joddi.modules.identity.dependencies import (
    get_client_ip,
    get_request_id,
    require_customer,
    verify_csrf,
)
from joddi.modules.identity.models import User
from joddi.modules.transactions.idempotency import (
    MoneyMovementResult,
    compute_request_hash,
    parse_idempotency_key,
)
from joddi.modules.transactions.schemas import (
    DepositRequest,
    PaginatedTransactions,
    TransactionDetailResponse,
    TransactionResponse,
    TransferRequest,
    WithdrawalRequest,
)
from joddi.modules.transactions.service import TransactionService

transactions_router = APIRouter(prefix="/api/v1/transactions", tags=["Transactions"])


def _to_json_response(result: MoneyMovementResult) -> JSONResponse:
    headers = {"Idempotency-Replayed": "true"} if result.replayed else None
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@transactions_router.post(
    "/deposits",
    status_code=status.HTTP_201_CREATED,
    response_model=TransactionResponse,
    operation_id="createDeposit",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("transactions:write", limit=30, window_seconds=60)),
    ],
)
async def create_deposit(
    payload: DepositRequest,
    request: Request,
    idempotency_key_raw: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(require_customer),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> JSONResponse:
    idem_key = parse_idempotency_key(idempotency_key_raw)
    req_hash = compute_request_hash(
        request.method, request.url.path, payload.model_dump(mode="json")
    )
    result = await TransactionService.execute_deposit(
        session_factory,
        user=current_user,
        data=payload,
        idempotency_key=idem_key,
        request_hash=req_hash,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return _to_json_response(result)


@transactions_router.post(
    "/withdrawals",
    status_code=status.HTTP_201_CREATED,
    response_model=TransactionResponse,
    operation_id="createWithdrawal",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("transactions:write", limit=30, window_seconds=60)),
    ],
)
async def create_withdrawal(
    payload: WithdrawalRequest,
    request: Request,
    idempotency_key_raw: str | None = Header(default=None, alias="Idempotency-Key"),
    x_step_up_token: str | None = Header(default=None, alias="X-Step-Up-Token"),
    x_mfa_code: str | None = Header(default=None, alias="X-MFA-Code"),
    current_user: User = Depends(require_customer),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> JSONResponse:
    idem_key = parse_idempotency_key(idempotency_key_raw)
    if x_mfa_code and x_mfa_code.strip():
        await enforce_rate_limit(
            request,
            None,
            scope="auth:mfa:inline",
            subject=str(current_user.id),
            limit=5,
            window_seconds=300,
        )
    req_hash = compute_request_hash(
        request.method, request.url.path, payload.model_dump(mode="json")
    )
    result = await TransactionService.execute_withdrawal(
        session_factory,
        user=current_user,
        data=payload,
        idempotency_key=idem_key,
        request_hash=req_hash,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
        step_up_token=x_step_up_token,
        mfa_code=x_mfa_code,
    )
    return _to_json_response(result)


@transactions_router.post(
    "/transfers",
    status_code=status.HTTP_201_CREATED,
    response_model=TransactionResponse,
    operation_id="createTransfer",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("transactions:write", limit=30, window_seconds=60)),
    ],
)
async def create_transfer(
    payload: TransferRequest,
    request: Request,
    idempotency_key_raw: str | None = Header(default=None, alias="Idempotency-Key"),
    x_step_up_token: str | None = Header(default=None, alias="X-Step-Up-Token"),
    x_mfa_code: str | None = Header(default=None, alias="X-MFA-Code"),
    current_user: User = Depends(require_customer),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> JSONResponse:
    idem_key = parse_idempotency_key(idempotency_key_raw)
    if x_mfa_code and x_mfa_code.strip():
        await enforce_rate_limit(
            request,
            None,
            scope="auth:mfa:inline",
            subject=str(current_user.id),
            limit=5,
            window_seconds=300,
        )
    req_hash = compute_request_hash(
        request.method, request.url.path, payload.model_dump(mode="json")
    )
    result = await TransactionService.execute_transfer(
        session_factory,
        user=current_user,
        data=payload,
        idempotency_key=idem_key,
        request_hash=req_hash,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
        step_up_token=x_step_up_token,
        mfa_code=x_mfa_code,
    )
    return _to_json_response(result)


@transactions_router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=PaginatedTransactions,
    operation_id="listTransactions",
)
async def list_transactions(
    request: Request,
    account_id: UUID | None = Query(default=None),
    txn_type: TransactionType | None = Query(default=None, alias="type"),
    txn_status: TransactionStatus | None = Query(default=None, alias="status"),
    category: TransactionCategory | None = Query(default=None),
    currency_code: CurrencyCode | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedTransactions:
    return await TransactionService.list_transactions(
        session,
        user=current_user,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
        account_id=account_id,
        txn_type=txn_type,
        txn_status=txn_status,
        category=category,
        currency_code=currency_code,
        from_date=from_date,
        to_date=to_date,
        cursor=cursor,
        limit=limit,
    )


@transactions_router.get(
    "/{transaction_id}",
    status_code=status.HTTP_200_OK,
    response_model=TransactionDetailResponse,
    operation_id="getTransactionDetail",
)
async def get_transaction_detail(
    transaction_id: UUID,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> TransactionDetailResponse:
    return await TransactionService.get_transaction_detail(
        session,
        user=current_user,
        transaction_id=transaction_id,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
