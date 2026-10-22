"""HTTP-only health endpoint."""

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from app.services.health_service import HealthChecker, check_dependencies


def build_health_router(health_checker: HealthChecker = check_dependencies) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def health() -> JSONResponse:
        dependency_health = await health_checker()
        response_status = status.HTTP_200_OK
        if not dependency_health.is_healthy:
            response_status = status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(content=dependency_health.as_response(), status_code=response_status)

    return router
