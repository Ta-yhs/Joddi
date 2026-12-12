"""FastAPI router for /api/v1/scheduled-transfers endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from joddi.core.database import get_db_session, get_db_session_factory
from joddi.core.rate_limit import enforce_rate_limit, rate_limit_dependency
from joddi.modules.identity.dependencies import (
    get_client_ip,
    get_request_id,
    require_customer,
    verify_csrf,
)
from joddi.modules.identity.models import User
from joddi.modules.scheduled.schemas import (
    CreateScheduledTransferRequest,
    ScheduledTransferListResponse,
    ScheduledTransferResponse,
    UpdateScheduledTransferRequest,
)
from joddi.modules.scheduled.service import ScheduledTransferService
from joddi.modules.transactions.idempotency import compute_request_hash, parse_idempotency_key

scheduled_router = APIRouter(
    prefix="/api/v1/scheduled-transfers",
    tags=["Scheduled Transfers"],
)


@scheduled_router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=ScheduledTransferListResponse,
    operation_id="listScheduledTransfers",
)
async def list_scheduled_transfers(
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> ScheduledTransferListResponse:
    rows = await ScheduledTransferService.list_scheduled_transfers(session, user=current_user)
    return ScheduledTransferListResponse(
        items=[ScheduledTransferResponse.from_orm_schedule(row, runs) for row, runs in rows]
    )


@scheduled_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ScheduledTransferResponse,
    operation_id="createScheduledTransfer",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("scheduled_transfers:write", limit=20, window_seconds=60)),
    ],
)
async def create_scheduled_transfer(
    payload: CreateScheduledTransferRequest,
    request: Request,
    idempotency_key_raw: str | None = Header(default=None, alias="Idempotency-Key"),
    x_step_up_token: str | None = Header(default=None, alias="X-Step-Up-Token"),
    x_mfa_code: str | None = Header(default=None, alias="X-MFA-Code"),
    current_user: User = Depends(require_customer),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_db_session_factory),
) -> JSONResponse:
    if x_mfa_code and x_mfa_code.strip():
        await enforce_rate_limit(
            request,
            None,
            scope="auth:mfa:inline",
            subject=str(current_user.id),
            limit=5,
            window_seconds=300,
        )
    idem_key = parse_idempotency_key(idempotency_key_raw) if idempotency_key_raw else None
    req_hash = (
        compute_request_hash(request.method, request.url.path, payload.model_dump(mode="json"))
        if idem_key is not None
        else None
    )
    result = await ScheduledTransferService.create_scheduled_transfer(
        session_factory,
        user=current_user,
        data=payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
        step_up_token=x_step_up_token,
        mfa_code=x_mfa_code,
        idempotency_key=idem_key,
        request_hash=req_hash,
    )
    headers = {"Idempotency-Replayed": "true"} if result.replayed else None
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@scheduled_router.patch(
    "/{schedule_id}",
    status_code=status.HTTP_200_OK,
    response_model=ScheduledTransferResponse,
    operation_id="updateScheduledTransfer",
    dependencies=[Depends(verify_csrf)],
)
async def update_scheduled_transfer(
    schedule_id: UUID,
    payload: UpdateScheduledTransferRequest,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> ScheduledTransferResponse:
    row, runs = await ScheduledTransferService.update_scheduled_transfer(
        session,
        user=current_user,
        schedule_id=schedule_id,
        data=payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return ScheduledTransferResponse.from_orm_schedule(row, runs)
