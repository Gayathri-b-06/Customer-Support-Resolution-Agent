"""Backend application factory."""

from fastapi import FastAPI

from app.api.routers.health import build_health_router
from app.services.health_service import HealthChecker, check_dependencies


def create_app(health_checker: HealthChecker = check_dependencies) -> FastAPI:
    app = FastAPI(title="Customer Support Resolution Agent")
    app.include_router(build_health_router(health_checker))
    return app


app = create_app()
