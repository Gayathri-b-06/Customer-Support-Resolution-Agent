"""Alembic environment for the application-owned PostgreSQL schema."""

from logging.config import fileConfig
from typing import cast

from sqlalchemy import engine_from_config, pool, text

import app.db.models.models  # noqa: F401
from alembic import context
from app.config import get_settings
from app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    """Use an explicit test override or the validated application setting."""
    configured_url = config.attributes.get("database_url")
    if configured_url is not None:
        return cast(str, configured_url)
    return get_settings().database_url.get_secret_value()


def run_migrations_offline() -> None:
    """Generate SQL with the same app-schema version-table location as online runs."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        include_schemas=True,
        version_table_schema="app",
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Create only the app schema before Alembic writes its version table."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _database_url()
    connectable = engine_from_config(configuration, prefix="sqlalchemy.", poolclass=pool.NullPool)

    with connectable.connect() as connection:
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS app"))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            version_table_schema="app",
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
