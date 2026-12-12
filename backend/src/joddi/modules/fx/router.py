"""FastAPI router for /api/v1/fx endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.database import get_db_session
from joddi.core.enums import CurrencyCode
from joddi.modules.fx.schemas import (
    ExchangeRateListResponse,
    ExchangeRateResponse,
    FxQuoteResponse,
)
from joddi.modules.fx.service import FxService, format_fx_quote
from joddi.modules.identity.dependencies import get_current_user
from joddi.modules.identity.models import User

fx_router = APIRouter(prefix="/api/v1/fx", tags=["FX"])


@fx_router.get(
    "/rates",
    status_code=status.HTTP_200_OK,
    response_model=ExchangeRateListResponse,
    operation_id="listExchangeRates",
)
async def list_exchange_rates(
    _current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ExchangeRateListResponse:
    rows = await FxService.list_active_rates(session)
    return ExchangeRateListResponse(rates=[ExchangeRateResponse.from_orm_rate(row) for row in rows])


@fx_router.get(
    "/quote",
    status_code=status.HTTP_200_OK,
    response_model=FxQuoteResponse,
    operation_id="getFxQuote",
)
async def get_fx_quote(
    from_currency: CurrencyCode = Query(...),
    to_currency: CurrencyCode = Query(...),
    amount: str = Query(..., min_length=1, max_length=32),
    _current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> FxQuoteResponse:
    quote = await FxService.quote_from_raw(
        session,
        from_currency=from_currency,
        to_currency=to_currency,
        raw_amount=amount,
    )
    return FxQuoteResponse(**format_fx_quote(quote))
