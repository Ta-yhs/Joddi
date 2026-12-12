"""Saved beneficiaries service with ownership enforcement and audit logging."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import AuditResult
from joddi.core.errors import AppError, ErrorCode
from joddi.modules.accounts.service import AccountService
from joddi.modules.audit.service import AuditService
from joddi.modules.beneficiaries.models import Beneficiary
from joddi.modules.beneficiaries.schemas import CreateBeneficiaryRequest, UpdateBeneficiaryRequest
from joddi.modules.identity.models import User

MAX_BENEFICIARIES_PER_USER = 50


class BeneficiaryService:
    """Domain service owning saved recipient favorites."""

    @staticmethod
    async def list_beneficiaries(session: AsyncSession, *, user: User) -> list[Beneficiary]:
        stmt = (
            select(Beneficiary)
            .where(Beneficiary.user_id == user.id)
            .order_by(Beneficiary.created_at.desc(), Beneficiary.id.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def create_beneficiary(
        session: AsyncSession,
        *,
        user: User,
        data: CreateBeneficiaryRequest,
        request_id: UUID,
        source_ip: str | None,
    ) -> Beneficiary:
        count_raw = (
            await session.execute(
                select(func.count(Beneficiary.id)).where(Beneficiary.user_id == user.id)
            )
        ).scalar_one()
        if int(count_raw or 0) >= MAX_BENEFICIARIES_PER_USER:
            raise AppError(
                code=ErrorCode.LIMIT_EXCEEDED,
                message=f"You can save at most {MAX_BENEFICIARIES_PER_USER} favorite recipients.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )

        lookup = await AccountService.lookup_recipient(session, account_number=data.account_number)
        if not lookup.can_receive:
            raise AppError(
                code=ErrorCode.ACCOUNT_INVALID_STATE,
                message="Closed accounts cannot be saved as beneficiaries.",
                status_code=status.HTTP_409_CONFLICT,
            )

        row = Beneficiary(
            user_id=user.id,
            account_number=lookup.account_number,
            nickname=data.nickname,
            recipient_display_name=lookup.recipient_display_name,
            currency_code=lookup.currency_code.value,
        )
        session.add(row)
        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise AppError(
                code=ErrorCode.BENEFICIARY_ALREADY_EXISTS,
                message="This recipient account is already saved in your favorites.",
                status_code=status.HTTP_409_CONFLICT,
            ) from exc

        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="BENEFICIARY_CREATED",
            target_type="beneficiary",
            target_id=str(row.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "account_number": row.account_number,
                "currency_code": row.currency_code,
            },
        )
        await session.commit()
        await session.refresh(row)
        return row

    @staticmethod
    async def _get_owned_or_404(
        session: AsyncSession,
        *,
        user: User,
        beneficiary_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> Beneficiary:
        row = (
            await session.execute(select(Beneficiary).where(Beneficiary.id == beneficiary_id))
        ).scalar_one_or_none()
        if row is None:
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Beneficiary not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if row.user_id != user.id:
            await AuditService.log_event(
                session,
                actor_id=user.id,
                actor_role=user.role,
                action="AUTHZ_DENIED",
                target_type="beneficiary",
                target_id=str(beneficiary_id),
                result=AuditResult.DENIED,
                request_id=request_id,
                source_ip=source_ip,
                details={"reason": "beneficiary_ownership_mismatch"},
            )
            await session.commit()
            raise AppError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Beneficiary not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return row

    @classmethod
    async def update_beneficiary(
        cls,
        session: AsyncSession,
        *,
        user: User,
        beneficiary_id: UUID,
        data: UpdateBeneficiaryRequest,
        request_id: UUID,
        source_ip: str | None,
    ) -> Beneficiary:
        row = await cls._get_owned_or_404(
            session,
            user=user,
            beneficiary_id=beneficiary_id,
            request_id=request_id,
            source_ip=source_ip,
        )
        row.nickname = data.nickname
        row.updated_at = datetime.now(UTC)
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="BENEFICIARY_UPDATED",
            target_type="beneficiary",
            target_id=str(row.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
        await session.refresh(row)
        return row

    @classmethod
    async def delete_beneficiary(
        cls,
        session: AsyncSession,
        *,
        user: User,
        beneficiary_id: UUID,
        request_id: UUID,
        source_ip: str | None,
    ) -> None:
        row = await cls._get_owned_or_404(
            session,
            user=user,
            beneficiary_id=beneficiary_id,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.delete(row)
        await AuditService.log_event(
            session,
            actor_id=user.id,
            actor_role=user.role,
            action="BENEFICIARY_DELETED",
            target_type="beneficiary",
            target_id=str(beneficiary_id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
        )
        await session.commit()
