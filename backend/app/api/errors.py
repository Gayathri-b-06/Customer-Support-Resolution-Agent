"""One short, structured error format for API failures."""

from __future__ import annotations

from typing import Any, cast

from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.auth import ErrorDetail, ErrorResponse

_OPENAPI_ERROR_DESCRIPTIONS = {
    400: "The request was rejected.",
    401: "Authentication is required or the supplied credentials are invalid.",
    403: "The signed-in role is not allowed to use this route.",
    404: "The requested record was not found or is not available to this user.",
    409: "The request conflicts with the current record state.",
    422: "Request validation failed.",
    500: "An unexpected server error occurred.",
    503: "The service is temporarily unavailable.",
}


def openapi_error_responses(
    *status_codes: int,
) -> dict[int | str, dict[str, Any]]:
    """Describe handled API errors without changing their runtime responses."""
    return {
        status_code: {
            "model": ErrorResponse,
            "description": _OPENAPI_ERROR_DESCRIPTIONS[status_code],
        }
        for status_code in status_codes
    }


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def api_error_handler(_request: Request, error: Exception) -> JSONResponse:
    api_error = cast(ApiError, error)
    body = ErrorResponse(error=ErrorDetail(code=api_error.code, message=api_error.message))
    return JSONResponse(status_code=api_error.status_code, content=body.model_dump())


def not_found_error_handler(_request: Request, _error: Exception) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(code="not_found", message="We couldn't find that.")
    )
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=body.model_dump())


def http_error_handler(_request: Request, error: Exception) -> JSONResponse:
    http_error = cast(StarletteHTTPException, error)
    code, message = _http_error_details(http_error.status_code)
    body = ErrorResponse(error=ErrorDetail(code=code, message=message))
    return JSONResponse(status_code=http_error.status_code, content=body.model_dump())


def validation_error_handler(
    _request: Request, _error: Exception
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(code="INVALID_REQUEST", message="Request validation failed.")
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content=body.model_dump()
    )


def unexpected_error_handler(_request: Request, _error: Exception) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(code="INTERNAL_ERROR", message="An unexpected error occurred.")
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=body.model_dump(),
    )


def _http_error_details(status_code: int) -> tuple[str, str]:
    if status_code == status.HTTP_404_NOT_FOUND:
        return "NOT_FOUND", "The requested resource was not found."
    if status_code == status.HTTP_405_METHOD_NOT_ALLOWED:
        return "METHOD_NOT_ALLOWED", "This method is not allowed."
    if status_code == status.HTTP_401_UNAUTHORIZED:
        return "AUTHENTICATION_REQUIRED", "Authentication is required."
    if status_code == status.HTTP_403_FORBIDDEN:
        return "FORBIDDEN", "You do not have permission to perform this action."
    return "REQUEST_FAILED", "The request could not be completed."
