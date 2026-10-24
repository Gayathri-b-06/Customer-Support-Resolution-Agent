"""Synchronous SQLAlchemy engine construction for application-owned database work."""

from sqlalchemy import Engine, create_engine

from app.config import get_settings


def create_database_engine(database_url: str) -> Engine:
    """Create a synchronous engine without connecting until a caller needs it."""
    return create_engine(database_url, pool_pre_ping=True)


def get_database_engine() -> Engine:
    """Create the development engine from validated application settings."""
    return create_database_engine(get_settings().database_url.get_secret_value())
