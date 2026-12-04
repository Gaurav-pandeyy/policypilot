"""Consistent errors for HTTP responses and SSE."""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class APIError(HTTPException):
    """An HTTP error with a stable code and safe message."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(status, {"code": code, "message": message})


async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Serialize errors without reflecting request content."""
    detail = exc.detail
    if not isinstance(detail, dict):
        detail = {"code": f"http_{exc.status_code}", "message": str(detail)}
    return JSONResponse({"error": detail}, exc.status_code, headers=exc.headers)


async def validation_error(request: Request, exc: Exception) -> JSONResponse:
    """Return a safe invalid-request message."""
    return JSONResponse(
        {"error": {"code": "invalid_request", "message": "Check the request fields and try again."}},
        status_code=422,
    )
