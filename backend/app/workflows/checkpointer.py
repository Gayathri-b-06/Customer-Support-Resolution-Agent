"""PostgreSQL checkpointer pinned to the dedicated langgraph schema."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url


@contextmanager
def open_postgres_checkpointer(database_url: str) -> Generator[PostgresSaver, None, None]:
    """Open a saver whose SQL search path cannot fall back to app or public."""
    parsed_url = make_url(database_url)
    if parsed_url.drivername == "postgresql+psycopg":
        parsed_url = parsed_url.set(drivername="postgresql")
    conninfo = parsed_url.render_as_string(hide_password=False)
    connection = psycopg.connect(conninfo, autocommit=True, row_factory=dict_row)
    try:
        connection.execute("SET search_path TO langgraph")
        yield PostgresSaver(connection)
    finally:
        connection.close()
