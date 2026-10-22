"""Small dependency checks used by the local health endpoint."""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

ComponentStatus = Literal["ok", "fail"]


@dataclass(frozen=True)
class DependencyHealth:
    database: ComponentStatus
    mock_service: ComponentStatus

    @property
    def is_healthy(self) -> bool:
        return self.database == "ok" and self.mock_service == "ok"

    def as_response(self) -> dict[str, str]:
        status = "healthy" if self.is_healthy else "unhealthy"
        return {
            "status": status,
            "database": self.database,
            "mock_service": self.mock_service,
        }


HealthChecker = Callable[[], Awaitable[DependencyHealth]]

_DEPENDENCY_TIMEOUT_SECONDS = 2.0
logger = logging.getLogger(__name__)


def _load_health_urls() -> tuple[str | None, str | None]:
    """Read only the temporary P1-1 health settings without exposing them."""
    # TODO(P1-2): I keep this tiny reader here until Pydantic Settings validates all configuration.
    database_url = os.environ.get("DATABASE_URL")
    mock_service_url = os.environ.get("PAYMENT_SERVICE_URL")
    return database_url, mock_service_url


def _log_failure(error: BaseException) -> ComponentStatus:
    logger.warning("%s", type(error).__name__)
    return "fail"


def _database_status(database_url: str | None) -> ComponentStatus:
    if not database_url:
        return _log_failure(RuntimeError())

    engine = None
    try:
        engine = create_engine(
            database_url,
            connect_args={"connect_timeout": int(_DEPENDENCY_TIMEOUT_SECONDS)},
            pool_pre_ping=True,
        )
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "ok"
    except SQLAlchemyError as error:
        return _log_failure(error)
    finally:
        if engine is not None:
            engine.dispose()


def _mock_health_url(payment_service_url: str) -> str:
    parsed_url = urlsplit(payment_service_url)
    if not parsed_url.scheme or not parsed_url.netloc:
        raise ValueError("PAYMENT_SERVICE_URL must include a scheme and host")
    return urlunsplit((parsed_url.scheme, parsed_url.netloc, "/health", "", ""))


async def _mock_service_status(mock_service_url: str | None) -> ComponentStatus:
    if not mock_service_url:
        return _log_failure(RuntimeError())

    try:
        async with httpx.AsyncClient(timeout=_DEPENDENCY_TIMEOUT_SECONDS) as client:
            response = await client.get(_mock_health_url(mock_service_url))
        return "ok" if response.status_code == 200 else "fail"
    except (httpx.HTTPError, ValueError) as error:
        return _log_failure(error)


async def check_dependencies() -> DependencyHealth:
    """Return component results without exposing configuration values."""
    database_url, mock_service_url = _load_health_urls()
    database_status = await asyncio.to_thread(_database_status, database_url)
    mock_service_status = await _mock_service_status(mock_service_url)
    return DependencyHealth(database=database_status, mock_service=mock_service_status)
