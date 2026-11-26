"""FastAPI router for /api/v1/admin endpoints (ADMIN role strictly enforced)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from finora.core.database import get_db_session, get_db_session_factory
from finora.core.enums import (
    AuditResult,
    ReconciliationRunType,
    TransactionStatus,
    TransactionType,
)
from finora.modules.accounts.schemas import AccountResponse
from finora.modules.admin.schemas import (
    AdminReasonRequest,
    PaginatedAuditLogs,
    PaginatedReconciliations,
    ReconciliationRunResponse,
    ReversalResponse,
)
from finora.modules.admin.service import AdminService
from finora.modules.identity.dependencies import (
    get_client_ip,
    get_request_id,
    require_admin,
    verify_csrf,
)
from finora.modules.identity.models import User
from finora.modules.transactions.idempotency import compute_request_hash, parse_idempotency_key
from finora.modules.transactions.schemas import PaginatedTransactions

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
    return AccountResponse.from_orm_account(account)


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
    return AccountResponse.from_orm_account(account)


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
    session: AsyncSession = Depends(get_db_session),
) -> ReconciliationRunResponse:
    run = await AdminService.trigger_reconciliation(
        session,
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
