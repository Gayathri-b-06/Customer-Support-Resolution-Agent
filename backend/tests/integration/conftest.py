"""Guarded PostgreSQL fixtures for migration and database-constraint tests."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from alembic import command
from app.config import Settings

LOCAL_DATABASE_HOSTS = {"localhost", "127.0.0.1", "::1"}
BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]


def _safe_test_database_url() -> str:
    """Load test settings without ever exposing a connection value in test output."""
    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as error:
        raise pytest.UsageError("Required database settings are missing or invalid") from error

    test_database_url = settings.test_database_url
    if test_database_url is None:
        raise pytest.UsageError("TEST_DATABASE_URL must be set")

    test_url = test_database_url.get_secret_value()
    _validate_test_database_url(test_url, settings.database_url.get_secret_value())
    return test_url


def _validate_test_database_url(test_url: str, database_url: str) -> None:
    """Reject unsafe test targets without including either URL in an error message."""
    if test_url == database_url:
        raise pytest.UsageError("TEST_DATABASE_URL must not equal DATABASE_URL")

    parsed_test_url = make_url(test_url)
    database_name = parsed_test_url.database or ""
    if "test" not in database_name.casefold():
        raise pytest.UsageError("TEST_DATABASE_URL database name must contain 'test'")
    if parsed_test_url.host not in LOCAL_DATABASE_HOSTS:
        raise pytest.UsageError("TEST_DATABASE_URL host must be local")


@dataclass(frozen=True)
class MigrationControl:
    """Keep every destructive test action scoped to the guarded test database."""

    database_url: str = field(repr=False)
    engine: Engine = field(repr=False)
    alembic_config: Config

    def reset_and_upgrade(self) -> None:
        """Start from no app schema, then prove the initial upgrade can create it."""
        with self.engine.begin() as connection:
            connection.execute(text("DROP SCHEMA IF EXISTS app CASCADE"))
        command.upgrade(self.alembic_config, "head")

    def downgrade(self) -> None:
        """Return the test database to an empty app schema after each test."""
        command.downgrade(self.alembic_config, "base")


@pytest.fixture(scope="session")
def migration_control() -> Generator[MigrationControl, None, None]:
    """Create a migration controller only after the URL passes every safety guard."""
    database_url = _safe_test_database_url()
    engine = create_engine(database_url, pool_pre_ping=True)
    alembic_config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
    alembic_config.set_main_option(
        "script_location", str(BACKEND_DIRECTORY / "alembic")
    )
    alembic_config.attributes["database_url"] = database_url
    control = MigrationControl(database_url, engine, alembic_config)
    yield control
    engine.dispose()


@pytest.fixture
def migrated_engine(migration_control: MigrationControl) -> Generator[Engine, None, None]:
    """Give each constraint test a clean, migrated test schema."""
    migration_control.reset_and_upgrade()
    try:
        yield migration_control.engine
    finally:
        migration_control.downgrade()
