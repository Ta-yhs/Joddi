"""FastAPI router for /api/v1/admin endpoints (ADMIN role strictly enforced)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.enums import (
    AuditResult,
    CurrencyCode,
    ReconciliationRunType,
    TransactionStatus,
    TransactionType,
)
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import format_monetary_amount
from joddi.modules.accounts.models import Account
from joddi.modules.accounts.schemas import AccountListResponse, AccountResponse
from joddi.modules.admin.schemas import (
    AdminReasonRequest,
    PaginatedAuditLogs,
    PaginatedReconciliations,
    ReconciliationRunResponse,
    ReversalResponse,
)
from joddi.modules.admin.service import AdminService
from joddi.modules.fx.schemas import ExchangeRateResponse, UpdateExchangeRateRequest
from joddi.modules.fx.service import FxService
from joddi.modules.holds_fees.schemas import (
    AccountHoldListResponse,
    AccountHoldResponse,
    ChargeFeeRequest,
    InterestRunRequest,
    InterestRunResponse,
    PlaceHoldRequest,
)
from joddi.modules.holds_fees.service import AccountHoldService
from joddi.modules.identity.dependencies import (
    get_client_ip,
    get_request_id,
    require_admin,
    verify_csrf,
)
from joddi.modules.identity.models import User
from joddi.modules.scheduled.schemas import ProcessDueScheduledResponse
from joddi.modules.scheduled.service import ScheduledTransferService
from joddi.modules.transactions.idempotency import (
    compute_request_hash,
    parse_idempotency_key,
    run_idempotent_with_retry,
)
from joddi.modules.transactions.schemas import PaginatedTransactions, TransactionResponse

admin_router = APIRouter(prefix="/api/v1/admin", tags=["Admin"])


@admin_router.get(
    "/transactions",
    status_code=status.HTTP_200_OK,
    response_model=PaginatedTransactions,
    operation_id="adminListTransactions",
)
async def admin_list_transactions(
    transaction_id: UUID | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    user_id: UUID | None = Query(default=None),
    txn_type: TransactionType | None = Query(default=None, alias="type"),
    txn_status: TransactionStatus | None = Query(default=None, alias="status"),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedTransactions:
    return await AdminService.list_transactions(
        session,
        transaction_id=transaction_id,
        account_id=account_id,
        user_id=user_id,
        txn_type=txn_type,
        txn_status=txn_status,
        from_date=from_date,
        to_date=to_date,
        cursor=cursor,
        limit=limit,
    )


@admin_router.post(
    "/transactions/{transaction_id}/reverse",
    status_code=status.HTTP_201_CREATED,
    response_model=ReversalResponse,
    operation_id="adminReverseTransaction",
    dependencies=[Depends(verify_csrf)],
)
async def admin_reverse_transaction(
    transaction_id: UUID,
    payload: AdminReasonRequest,
    request: Request,
    idempotency_key_raw: str | None = Header(default=None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> JSONResponse:
    idem_key = parse_idempotency_key(idempotency_key_raw)
    req_hash = compute_request_hash(
        request.method, request.url.path, payload.model_dump(mode="json")
    )
    result = await AdminService.reverse_transaction(
        session_factory,
        admin=admin,
        transaction_id=transaction_id,
        reason=payload.reason,
        idempotency_key=idem_key,
        request_hash=req_hash,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    headers = {"Idempotency-Replayed": "true"} if result.replayed else None
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@admin_router.post(
    "/accounts/{account_id}/freeze",
    status_code=status.HTTP_200_OK,
    response_model=AccountResponse,
    operation_id="adminFreezeAccount",
    dependencies=[Depends(verify_csrf)],
)
async def admin_freeze_account(
    account_id: UUID,
    payload: AdminReasonRequest,
    request: Request,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AccountResponse:
    account = await AdminService.freeze_account(
        session,
        admin=admin,
        account_id=account_id,
        reason=payload.reason,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    held = await AccountHoldService.compute_held_balance(session, account.id)
    return AccountResponse.from_orm_account(account, held_balance=held)


@admin_router.post(
    "/accounts/{account_id}/unfreeze",
    status_code=status.HTTP_200_OK,
    response_model=AccountResponse,
    operation_id="adminUnfreezeAccount",
    dependencies=[Depends(verify_csrf)],
)
async def admin_unfreeze_account(
    account_id: UUID,
    payload: AdminReasonRequest,
    request: Request,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AccountResponse:
    account = await AdminService.unfreeze_account(
        session,
        admin=admin,
        account_id=account_id,
        reason=payload.reason,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    held = await AccountHoldService.compute_held_balance(session, account.id)
    return AccountResponse.from_orm_account(account, held_balance=held)


@admin_router.post(
    "/reconciliations",
    status_code=status.HTTP_201_CREATED,
    response_model=ReconciliationRunResponse,
    operation_id="adminTriggerReconciliation",
    dependencies=[Depends(verify_csrf)],
)
async def admin_trigger_reconciliation(
    request: Request,
    admin: User = Depends(require_admin),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> ReconciliationRunResponse:
    run = await AdminService.trigger_reconciliation(
        session_factory,
        triggered_by_user=admin,
        run_type=ReconciliationRunType.ON_DEMAND,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return ReconciliationRunResponse.from_orm_run(run)


@admin_router.get(
    "/reconciliations",
    status_code=status.HTTP_200_OK,
    response_model=PaginatedReconciliations,
    operation_id="adminListReconciliations",
)
async def admin_list_reconciliations(
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedReconciliations:
    return await AdminService.list_reconciliations(session, cursor=cursor, limit=limit)


@admin_router.get(
    "/reconciliations/{run_id}",
    status_code=status.HTTP_200_OK,
    response_model=ReconciliationRunResponse,
    operation_id="adminGetReconciliation",
)
async def admin_get_reconciliation(
    run_id: UUID,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> ReconciliationRunResponse:
    run = await AdminService.get_reconciliation(session, run_id=run_id)
    return ReconciliationRunResponse.from_orm_run(run)


@admin_router.get(
    "/audit-logs",
    status_code=status.HTTP_200_OK,
    response_model=PaginatedAuditLogs,
    operation_id="adminListAuditLogs",
)
async def admin_list_audit_logs(
    actor_id: UUID | None = Query(default=None),
    action: str | None = Query(default=None),
    target_type: str | None = Query(default=None),
    result: AuditResult | None = Query(default=None),
    request_id: UUID | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedAuditLogs:
    return await AdminService.list_audit_logs(
        session,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        result=result,
        request_id=request_id,
        from_date=from_date,
        to_date=to_date,
        cursor=cursor,
        limit=limit,
    )


@admin_router.put(
    "/exchange-rates",
    status_code=status.HTTP_200_OK,
    response_model=ExchangeRateResponse,
    operation_id="adminUpdateExchangeRate",
    dependencies=[Depends(verify_csrf)],
)
async def admin_update_exchange_rate(
    payload: UpdateExchangeRateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> ExchangeRateResponse:
    row = await FxService.update_rate(
        session,
        admin=admin,
        base_currency=payload.base_currency,
        quote_currency=payload.quote_currency,
        rate=Decimal(payload.rate),
        spread_bps=payload.spread_bps,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return ExchangeRateResponse.from_orm_rate(row)


@admin_router.post(
    "/scheduled-transfers/process-due",
    status_code=status.HTTP_200_OK,
    response_model=ProcessDueScheduledResponse,
    operation_id="adminProcessDueScheduledTransfers",
    dependencies=[Depends(verify_csrf)],
)
async def admin_process_due_scheduled_transfers(
    request: Request,
    admin: User = Depends(require_admin),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> ProcessDueScheduledResponse:
    return await ScheduledTransferService.process_due_transfers(
        session_factory,
        triggered_by_user=admin,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )


@admin_router.get(
    "/accounts",
    status_code=status.HTTP_200_OK,
    response_model=AccountListResponse,
    operation_id="adminListAccounts",
)
async def admin_list_accounts(
    account_number: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AccountListResponse:
    return await AdminService.list_accounts(session, account_number=account_number, limit=limit)


@admin_router.get(
    "/accounts/{account_id}/holds",
    status_code=status.HTTP_200_OK,
    response_model=AccountHoldListResponse,
    operation_id="adminListAccountHolds",
)
async def admin_list_account_holds(
    account_id: UUID,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AccountHoldListResponse:
    account = (
        await session.execute(select(Account).where(Account.id == account_id))
    ).scalar_one_or_none()
    if account is None:
        raise AppError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Account not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    holds, held = await AccountHoldService.list_holds_for_account(session, account_id=account.id)
    ccy = CurrencyCode(account.currency_code)
    return AccountHoldListResponse(
        items=[AccountHoldResponse.from_orm_hold(h) for h in holds],
        held_balance=format_monetary_amount(held, ccy),
        currency_code=ccy,
    )


@admin_router.post(
    "/accounts/{account_id}/holds",
    status_code=status.HTTP_201_CREATED,
    response_model=AccountHoldResponse,
    operation_id="adminPlaceAccountHold",
    dependencies=[Depends(verify_csrf)],
)
async def admin_place_account_hold(
    account_id: UUID,
    payload: PlaceHoldRequest,
    request: Request,
    idempotency_key_raw: str | None = Header(default=None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> AccountHoldResponse | JSONResponse:
    req_id = get_request_id(request)
    src_ip = get_client_ip(request)
    if idempotency_key_raw is None:
        hold = await AccountHoldService.place_hold(
            session,
            admin=admin,
            account_id=account_id,
            data=payload,
            request_id=req_id,
            source_ip=src_ip,
        )
        return AccountHoldResponse.from_orm_hold(hold)

    idem_key = parse_idempotency_key(idempotency_key_raw)
    req_hash = compute_request_hash(
        request.method, request.url.path, payload.model_dump(mode="json")
    )

    async def _post(idem_session: AsyncSession, record_id: UUID) -> AccountHoldResponse:
        hold = await AccountHoldService.place_hold(
            idem_session,
            admin=admin,
            account_id=account_id,
            data=payload,
            request_id=req_id,
            source_ip=src_ip,
            idempotency_record_id=record_id,
        )
        return AccountHoldResponse.from_orm_hold(hold)

    result = await run_idempotent_with_retry(
        session_factory,
        user_id=admin.id,
        idempotency_key=idem_key,
        request_hash=req_hash,
        request_id=req_id,
        posting_fn=_post,
        success_status_code=status.HTTP_201_CREATED,
    )
    headers = {"Idempotency-Replayed": "true"} if result.replayed else None
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@admin_router.post(
    "/holds/{hold_id}/release",
    status_code=status.HTTP_200_OK,
    response_model=AccountHoldResponse,
    operation_id="adminReleaseAccountHold",
    dependencies=[Depends(verify_csrf)],
)
async def admin_release_account_hold(
    hold_id: UUID,
    payload: AdminReasonRequest,
    request: Request,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AccountHoldResponse:
    hold = await AccountHoldService.release_hold(
        session,
        admin=admin,
        hold_id=hold_id,
        reason=payload.reason,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return AccountHoldResponse.from_orm_hold(hold)


@admin_router.post(
    "/holds/{hold_id}/capture",
    status_code=status.HTTP_200_OK,
    response_model=AccountHoldResponse,
    operation_id="adminCaptureAccountHold",
    dependencies=[Depends(verify_csrf)],
)
async def admin_capture_account_hold(
    hold_id: UUID,
    payload: AdminReasonRequest,
    request: Request,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AccountHoldResponse:
    hold = await AccountHoldService.capture_hold(
        session,
        admin=admin,
        hold_id=hold_id,
        reason=payload.reason,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return AccountHoldResponse.from_orm_hold(hold)


@admin_router.post(
    "/accounts/{account_id}/fees",
    status_code=status.HTTP_201_CREATED,
    response_model=TransactionResponse,
    operation_id="adminChargeAccountFee",
    dependencies=[Depends(verify_csrf)],
)
async def admin_charge_account_fee(
    account_id: UUID,
    payload: ChargeFeeRequest,
    request: Request,
    idempotency_key_raw: str | None = Header(default=None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> TransactionResponse | JSONResponse:
    req_id = get_request_id(request)
    src_ip = get_client_ip(request)
    if idempotency_key_raw is None:
        txn = await AccountHoldService.charge_fee(
            session,
            admin=admin,
            account_id=account_id,
            data=payload,
            request_id=req_id,
            source_ip=src_ip,
        )
        return TransactionResponse.from_orm_transaction(txn)

    idem_key = parse_idempotency_key(idempotency_key_raw)
    req_hash = compute_request_hash(
        request.method, request.url.path, payload.model_dump(mode="json")
    )

    async def _post(idem_session: AsyncSession, record_id: UUID) -> TransactionResponse:
        txn = await AccountHoldService.charge_fee(
            idem_session,
            admin=admin,
            account_id=account_id,
            data=payload,
            request_id=req_id,
            source_ip=src_ip,
            idempotency_record_id=record_id,
        )
        return TransactionResponse.from_orm_transaction(txn)

    result = await run_idempotent_with_retry(
        session_factory,
        user_id=admin.id,
        idempotency_key=idem_key,
        request_hash=req_hash,
        request_id=req_id,
        posting_fn=_post,
        success_status_code=status.HTTP_201_CREATED,
    )
    headers = {"Idempotency-Replayed": "true"} if result.replayed else None
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@admin_router.post(
    "/interest/run",
    status_code=status.HTTP_200_OK,
    response_model=InterestRunResponse,
    operation_id="adminRunInterest",
    dependencies=[Depends(verify_csrf)],
)
async def admin_run_interest(
    payload: InterestRunRequest,
    request: Request,
    admin: User = Depends(require_admin),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> InterestRunResponse:
    return await AccountHoldService.run_interest(
        session_factory,
        admin=admin,
        data=payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
