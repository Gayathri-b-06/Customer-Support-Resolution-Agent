"""Local mock-service application factory."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .admin import build_admin_router
from .errors import (
    MockServiceError,
    http_error_handler,
    mock_service_error_handler,
    unexpected_error_handler,
    validation_error_handler,
)
from .payments.router import build_payments_router
from .shipping.router import build_shipping_router
from .state import MockState
from .ticketing.router import build_ticketing_router


def create_app() -> FastAPI:
    app = FastAPI(title="Customer Support Mock Services")
    app.state.mock_state = MockState()
    app.add_exception_handler(MockServiceError, mock_service_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(build_admin_router())
    app.include_router(build_payments_router())
    app.include_router(build_shipping_router())
    app.include_router(build_ticketing_router())
    return app


app = create_app()
