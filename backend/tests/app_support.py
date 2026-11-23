"""Safe app construction helpers for backend tests."""

from __future__ import annotations

import asyncio

from fastapi import FastAPI

from app.config import Settings
from app.main import create_app as _create_app
from app.services import health_service
from app.services.health_service import DependencyHealth, HealthChecker
from app.workflows.runner import WorkflowRunner
from scripts.database_guards import safe_test_database_url


async def _synthetic_health() -> DependencyHealth:
    """Keep health checks in ordinary tests independent of databases and services."""
    return DependencyHealth(database="ok", mock_service="ok")


def _guarded_health_checker(settings: Settings) -> HealthChecker:
    """Probe only the guarded test database when a test explicitly asks for it."""
    database_url = safe_test_database_url(settings)

    async def check() -> DependencyHealth:
        database_status = await asyncio.to_thread(
            health_service._database_status, database_url
        )
        mock_status = await health_service._mock_service_status(
            settings.payment_service_url
        )
        return DependencyHealth(database=database_status, mock_service=mock_status)

    return check


def build_test_app(
    *,
    health_checker: HealthChecker | None = None,
    real_health_settings: Settings | None = None,
    workflow_runner: WorkflowRunner | None = None,
    enable_production_workflow: bool = False,
) -> FastAPI:
    """Build an app with synthetic health by default, or guarded test health on request."""
    if health_checker is not None and real_health_settings is not None:
        raise ValueError("Choose either an injected health checker or guarded real health")

    selected_checker: HealthChecker
    if real_health_settings is not None:
        selected_checker = _guarded_health_checker(real_health_settings)
    else:
        selected_checker = health_checker or _synthetic_health

    return _create_app(
        health_checker=selected_checker,
        workflow_runner=workflow_runner,
        enable_production_workflow=enable_production_workflow,
    )
