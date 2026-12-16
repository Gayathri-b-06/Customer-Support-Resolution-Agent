"""Backend application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.errors import (
    ApiError,
    api_error_handler,
    http_error_handler,
    not_found_error_handler,
    unexpected_error_handler,
    validation_error_handler,
)
from app.api.routers.approvals import build_approvals_router
from app.api.routers.auth import build_auth_router
from app.api.routers.evidence import build_evidence_router
from app.api.routers.health import build_health_router
from app.api.routers.messages import build_messages_router
from app.api.routers.orders import build_orders_router
from app.api.routers.policies import build_policies_router
from app.api.routers.reviewer_tickets import build_reviewer_tickets_router
from app.api.routers.runs import build_runs_router
from app.api.routers.tickets import build_tickets_router
from app.config import get_settings
from app.db.session import create_database_engine
from app.services.health_service import HealthChecker, check_dependencies
from app.services.ownership import NotFoundError
from app.workflows.runner import WorkflowRunner


def create_app(
    health_checker: HealthChecker = check_dependencies,
    workflow_runner: WorkflowRunner | None = None,
    *,
    enable_production_workflow: bool = False,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        runner = workflow_runner
        engine = None
        if enable_production_workflow and runner is None:
            settings = get_settings()
            engine = create_database_engine(settings.database_url.get_secret_value())
            from app.workflows.production import build_production_workflow_runner

            runner = build_production_workflow_runner(
                settings=settings,
                engine=engine,
                session_factory=sessionmaker(bind=engine, expire_on_commit=False),
            )
            _app.state.workflow_runner = runner
        if runner is not None:
            runner.recover_unfinished()
        try:
            yield
        finally:
            if runner is not None:
                runner.close()
            if engine is not None:
                engine.dispose()

    app = FastAPI(title="Customer Support Resolution Agent", lifespan=lifespan)
    app.state.workflow_runner = workflow_runner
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
    app.include_router(build_runs_router())
    app.include_router(build_approvals_router())
    app.include_router(build_policies_router())
    app.include_router(build_reviewer_tickets_router())
    return app


app = create_app(enable_production_workflow=True)
