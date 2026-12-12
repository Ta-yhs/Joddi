"""Standardized API error codes, envelope schema, and FastAPI exception handlers."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("joddi.errors")


class ErrorCode(StrEnum):
    """Canonical error codes matching Joddi API Specification Section 4.3."""

    INVALID_REQUEST = "INVALID_REQUEST"
    AUTH_UNAUTHORIZED = "AUTH_UNAUTHORIZED"
    AUTH_INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"
    AUTH_TOKEN_REUSE_DETECTED = "AUTH_TOKEN_REUSE_DETECTED"  # noqa: S105
    AUTH_FORBIDDEN = "AUTH_FORBIDDEN"
    AUTH_ACCOUNT_LOCKED = "AUTH_ACCOUNT_LOCKED"
    AUTH_USER_SUSPENDED = "AUTH_USER_SUSPENDED"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    EMAIL_ALREADY_EXISTS = "EMAIL_ALREADY_EXISTS"
    IDEMPOTENCY_IN_FLIGHT = "IDEMPOTENCY_IN_FLIGHT"
    TRANSACTION_ALREADY_REVERSED = "TRANSACTION_ALREADY_REVERSED"
    ACCOUNT_NON_ZERO_BALANCE = "ACCOUNT_NON_ZERO_BALANCE"
    ACCOUNT_INVALID_STATE = "ACCOUNT_INVALID_STATE"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    IDEMPOTENCY_PAYLOAD_MISMATCH = "IDEMPOTENCY_PAYLOAD_MISMATCH"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    SAME_ACCOUNT_TRANSFER = "SAME_ACCOUNT_TRANSFER"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    MAX_ACCOUNTS_REACHED = "MAX_ACCOUNTS_REACHED"
    REVERSAL_NOT_ALLOWED = "REVERSAL_NOT_ALLOWED"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    MFA_STEP_UP_REQUIRED = "MFA_STEP_UP_REQUIRED"
    MFA_ENROLLMENT_REQUIRED = "MFA_ENROLLMENT_REQUIRED"
    MFA_INVALID_CODE = "MFA_INVALID_CODE"
    MFA_ALREADY_ENABLED = "MFA_ALREADY_ENABLED"
    MFA_NOT_ENABLED = "MFA_NOT_ENABLED"
    INVALID_ACTION_TOKEN = "INVALID_ACTION_TOKEN"  # noqa: S105
    EMAIL_NOT_VERIFIED = "EMAIL_NOT_VERIFIED"
    FX_RATE_UNAVAILABLE = "FX_RATE_UNAVAILABLE"
    FX_RATE_SLIPPAGE = "FX_RATE_SLIPPAGE"
    BENEFICIARY_ALREADY_EXISTS = "BENEFICIARY_ALREADY_EXISTS"
    SCHEDULED_TRANSFER_INVALID_STATE = "SCHEDULED_TRANSFER_INVALID_STATE"
    HOLD_INVALID_STATE = "HOLD_INVALID_STATE"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR"
    AI_PROVIDER_UNAVAILABLE = "AI_PROVIDER_UNAVAILABLE"


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody
    request_id: str
    timestamp: datetime


class AppError(Exception):
    """Domain/application error translated directly into ErrorEnvelope."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.headers = headers


def _get_request_id(request: Request) -> str:
    req_id: str | None = getattr(request.state, "request_id", None)
    return req_id if req_id else str(uuid4())


def _build_error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    envelope = ErrorEnvelope(
        error=ErrorBody(code=code, message=message, details=details),
        request_id=_get_request_id(request),
        timestamp=datetime.now(UTC),
    )
    return JSONResponse(
        status_code=status_code,
        content=envelope.model_dump(mode="json"),
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach standardized JSON error handlers to the FastAPI app."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _build_error_response(
            request=request,
            status_code=exc.status_code,
            code=exc.code.value,
            message=exc.message,
            details=exc.details,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _build_error_response(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=ErrorCode.VALIDATION_ERROR.value,
            message="Request validation failed.",
            details={"errors": jsonable_encoder(exc.errors())},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = (
            ErrorCode.RESOURCE_NOT_FOUND.value
            if exc.status_code == status.HTTP_404_NOT_FOUND
            else ErrorCode.INVALID_REQUEST.value
        )
        return _build_error_response(
            request=request,
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled exception during %s %s (request_id=%s)",
            request.method,
            request.url.path,
            _get_request_id(request),
        )
        return _build_error_response(
            request=request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            message="An unexpected internal error occurred.",
        )
