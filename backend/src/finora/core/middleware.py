"""HTTP middlewares for request correlation ID propagation."""

from __future__ import annotations

from uuid import UUID, uuid4

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

REQUEST_ID_HEADER = "X-Request-ID"


def _normalize_request_id(raw_value: str | None) -> str:
    if raw_value:
        try:
            return str(UUID(raw_value))
        except ValueError:
            pass
    return str(uuid4())


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Ensure every request and response carries a valid UUID X-Request-ID header."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = _normalize_request_id(request.headers.get(REQUEST_ID_HEADER))
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        rate_limit_headers: dict[str, str] | None = getattr(
            request.state, "rate_limit_headers", None
        )
        if rate_limit_headers:
            for key, value in rate_limit_headers.items():
                if key not in response.headers:
                    response.headers[key] = value
        return response
