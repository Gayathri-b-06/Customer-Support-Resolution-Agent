"""Small structured errors shared by the local mock endpoints."""

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class MockServiceError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


async def mock_service_error_handler(
    _request: Request, error: Exception
) -> JSONResponse:
    if not isinstance(error, MockServiceError):
        return _unexpected_response()
    return JSONResponse(
        status_code=error.status_code,
        content={"error": {"code": error.code, "message": error.message}},
    )


async def validation_error_handler(
    _request: Request, _error: Exception
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "INVALID_REQUEST", "message": "The request is invalid."}},
    )


async def http_error_handler(
    _request: Request, error: Exception
) -> JSONResponse:
    if not isinstance(error, StarletteHTTPException):
        return _unexpected_response()
    if error.status_code == 404:
        code, message = "NOT_FOUND", "The requested resource was not found."
    elif error.status_code == 405:
        code, message = "METHOD_NOT_ALLOWED", "The request method is not allowed."
    else:
        code, message = "HTTP_ERROR", "The request could not be completed."
    return JSONResponse(
        status_code=error.status_code,
        content={"error": {"code": code, "message": message}},
    )


async def unexpected_error_handler(_request: Request, _error: Exception) -> JSONResponse:
    return _unexpected_response()


def _unexpected_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "INTERNAL_ERROR", "message": "The mock service failed."}},
    )
