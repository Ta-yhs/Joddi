"""FastAPI router for /api/v1/accounts endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from finora.core.database import get_db_session
from finora.core.enums import AccountStatus, CurrencyCode
from finora.core.rate_limit import rate_limit_dependency
from finora.modules.accounts.schemas import (
    AccountDetailResponse,
    AccountListResponse,
    AccountLookupResponse,
    AccountResponse,
    CreateAccountRequest,
)
from finora.modules.accounts.service import AccountService
from finora.modules.identity.dependencies import (
    get_client_ip,
    get_request_id,
    require_customer,
    verify_csrf,
)
from finora.modules.identity.models import User

accounts_router = APIRouter(prefix="/api/v1/accounts", tags=["Accounts"])


@accounts_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=AccountResponse,
    operation_id="createAccount",
    dependencies=[Depends(verify_csrf)],
)
async def create_account(
    payload: CreateAccountRequest,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> AccountResponse:
    account = await AccountService.create_account(
        session,
        user=current_user,
        currency_code=payload.currency_code,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return AccountResponse.from_orm_account(account)


@accounts_router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=AccountListResponse,
    operation_id="listAccounts",
)
async def list_accounts(
    account_status: AccountStatus | None = Query(default=None, alias="status"),
    currency_code: CurrencyCode | None = Query(default=None),
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> AccountListResponse:
    return await AccountService.list_accounts(
        session,
        user=current_user,
        status_filter=account_status,
        currency_filter=currency_code,
    )


@accounts_router.get(
    "/lookup",
    status_code=status.HTTP_200_OK,
    response_model=AccountLookupResponse,
    operation_id="lookupAccountRecipient",
    dependencies=[Depends(rate_limit_dependency("accounts:lookup", limit=20, window_seconds=60))],
)
async def lookup_account_recipient(
    account_number: str = Query(min_length=6, max_length=32),
    _current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> AccountLookupResponse:
    return await AccountService.lookup_recipient(session, account_number=account_number)


@accounts_router.get(
    "/{account_id}",
    status_code=status.HTTP_200_OK,
    response_model=AccountDetailResponse,
    operation_id="getAccountDetail",
)
async def get_account_detail(
    account_id: UUID,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> AccountDetailResponse:
    return await AccountService.get_account_detail(
        session,
        user=current_user,
        account_id=account_id,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )


@accounts_router.post(
    "/{account_id}/close",
    status_code=status.HTTP_200_OK,
    response_model=AccountResponse,
    operation_id="closeAccount",
    dependencies=[Depends(verify_csrf)],
)
async def close_account(
    account_id: UUID,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> AccountResponse:
    closed = await AccountService.close_account(
        session,
        user=current_user,
        account_id=account_id,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return AccountResponse.from_orm_account(closed)
