"""FastAPI router for /api/v1/beneficiaries endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.database import get_db_session
from joddi.core.rate_limit import rate_limit_dependency
from joddi.modules.beneficiaries.schemas import (
    BeneficiaryListResponse,
    BeneficiaryResponse,
    CreateBeneficiaryRequest,
    UpdateBeneficiaryRequest,
)
from joddi.modules.beneficiaries.service import BeneficiaryService
from joddi.modules.identity.dependencies import (
    get_client_ip,
    get_request_id,
    require_customer,
    verify_csrf,
)
from joddi.modules.identity.models import User

beneficiaries_router = APIRouter(prefix="/api/v1/beneficiaries", tags=["Beneficiaries"])


@beneficiaries_router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=BeneficiaryListResponse,
    operation_id="listBeneficiaries",
)
async def list_beneficiaries(
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> BeneficiaryListResponse:
    rows = await BeneficiaryService.list_beneficiaries(session, user=current_user)
    return BeneficiaryListResponse(items=[BeneficiaryResponse.model_validate(row) for row in rows])


@beneficiaries_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=BeneficiaryResponse,
    operation_id="createBeneficiary",
    dependencies=[
        Depends(verify_csrf),
        Depends(rate_limit_dependency("beneficiaries:write", limit=30, window_seconds=60)),
    ],
)
async def create_beneficiary(
    payload: CreateBeneficiaryRequest,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> BeneficiaryResponse:
    row = await BeneficiaryService.create_beneficiary(
        session,
        user=current_user,
        data=payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return BeneficiaryResponse.model_validate(row)


@beneficiaries_router.patch(
    "/{beneficiary_id}",
    status_code=status.HTTP_200_OK,
    response_model=BeneficiaryResponse,
    operation_id="updateBeneficiary",
    dependencies=[Depends(verify_csrf)],
)
async def update_beneficiary(
    beneficiary_id: UUID,
    payload: UpdateBeneficiaryRequest,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> BeneficiaryResponse:
    row = await BeneficiaryService.update_beneficiary(
        session,
        user=current_user,
        beneficiary_id=beneficiary_id,
        data=payload,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
    return BeneficiaryResponse.model_validate(row)


@beneficiaries_router.delete(
    "/{beneficiary_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteBeneficiary",
    dependencies=[Depends(verify_csrf)],
)
async def delete_beneficiary(
    beneficiary_id: UUID,
    request: Request,
    current_user: User = Depends(require_customer),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await BeneficiaryService.delete_beneficiary(
        session,
        user=current_user,
        beneficiary_id=beneficiary_id,
        request_id=get_request_id(request),
        source_ip=get_client_ip(request),
    )
