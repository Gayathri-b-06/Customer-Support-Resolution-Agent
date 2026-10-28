"""Backend application factory."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.errors import (
    ApiError,
    api_error_handler,
    http_error_handler,
    not_found_error_handler,
    unexpected_error_handler,
    validation_error_handler,
)
from app.api.routers.auth import build_auth_router
from app.api.routers.evidence import build_evidence_router
from app.api.routers.health import build_health_router
from app.api.routers.messages import build_messages_router
from app.api.routers.orders import build_orders_router
from app.api.routers.tickets import build_tickets_router
from app.services.health_service import HealthChecker, check_dependencies
from app.services.ownership import NotFoundError


def create_app(health_checker: HealthChecker = check_dependencies) -> FastAPI:
    app = FastAPI(title="Customer Support Resolution Agent")
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(NotFoundError, not_found_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)
    app.include_router(build_health_router(health_checker))
    app.include_router(build_auth_router())
    app.include_router(build_orders_router())
    app.include_router(build_tickets_router())
    app.include_router(build_messages_router())
    app.include_router(build_evidence_router())
    return app


app = create_app()
