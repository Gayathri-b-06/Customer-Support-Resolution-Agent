"""Shared safety checks for scripts and tests that may reset the test database."""

from __future__ import annotations

from pydantic import SecretStr
from sqlalchemy.engine import make_url

from app.config import Settings, get_settings

LOCAL_DATABASE_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class TestDatabaseGuardError(ValueError):
    """A short, secret-free explanation of why a test database was refused."""


def safe_test_database_url(settings: Settings | None = None) -> str:
    """Return TEST_DATABASE_URL only after all safety checks pass."""
    configured = settings or get_settings()
    test_url = configured.test_database_url
    database_url = configured.database_url
    if test_url is None:
        raise TestDatabaseGuardError("TEST_DATABASE_URL must be configured")
    test_url_value = test_url.get_secret_value()
    _validate_test_database_url(
        test_url_value,
        database_url.get_secret_value() if isinstance(database_url, SecretStr) else None,
    )
    return test_url_value


def validate_test_database_url(test_url: str, database_url: str | None) -> str:
    """Validate a URL and return its database name without exposing credentials."""
    if database_url is not None and test_url == database_url:
        raise TestDatabaseGuardError("TEST_DATABASE_URL must not equal DATABASE_URL")

    parsed_test_url = make_url(test_url)
    database_name = parsed_test_url.database or ""
    if "test" not in database_name.casefold():
        raise TestDatabaseGuardError("TEST_DATABASE_URL database name must contain 'test'")
    if parsed_test_url.host not in LOCAL_DATABASE_HOSTS:
        raise TestDatabaseGuardError("TEST_DATABASE_URL host must be local")
    return database_name


def _validate_test_database_url(test_url: str, database_url: str | None) -> None:
    """Keep URL validation private when callers need only the guarded URL."""
    validate_test_database_url(test_url, database_url)
