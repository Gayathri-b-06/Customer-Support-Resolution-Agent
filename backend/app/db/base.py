"""Shared SQLAlchemy metadata for business tables in the app schema."""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Keep business tables separate from future LangGraph-owned tables."""

    metadata = MetaData(schema="app")
