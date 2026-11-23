"""Tests for the dependency-health endpoint."""

from collections.abc import Awaitable, Callable

from fastapi.testclient import TestClient

from app.services.health_service import ComponentStatus, DependencyHealth, _mock_health_url
from tests.app_support import build_test_app

HealthChecker = Callable[[], Awaitable[DependencyHealth]]


def _checker(database: ComponentStatus, mock_service: ComponentStatus) -> HealthChecker:
    async def check() -> DependencyHealth:
        return DependencyHealth(database=database, mock_service=mock_service)

    return check


def test_health_returns_ok_when_dependencies_are_available() -> None:
    client = TestClient(build_test_app(health_checker=_checker("ok", "ok")))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "database": "ok", "mock_service": "ok"}


def test_health_returns_component_status_when_database_is_unavailable() -> None:
    client = TestClient(build_test_app(health_checker=_checker("fail", "ok")))

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unhealthy", "database": "fail", "mock_service": "ok"}


def test_mock_health_url_uses_only_the_payment_service_origin() -> None:
    assert _mock_health_url("http://127.0.0.1:8100/payments") == "http://127.0.0.1:8100/health"
