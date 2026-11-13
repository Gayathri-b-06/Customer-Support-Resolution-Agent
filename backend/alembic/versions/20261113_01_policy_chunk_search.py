"""Add embeddings and generated keyword search to policy chunks.

Revision ID: 20261113_01
Revises: 20261024_01
Create Date: 2026-11-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261113_01"
down_revision: str | None = "20261024_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_SCHEMA = "app"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        "ALTER TABLE app.policy_chunks ADD COLUMN embedding vector(2048) NULL"
    )
    op.add_column(
        "policy_chunks",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english'::regconfig, content)", persisted=True),
            nullable=False,
        ),
        schema=APP_SCHEMA,
    )
    op.create_index(
        "ix_policy_chunks_search_vector",
        "policy_chunks",
        ["search_vector"],
        unique=False,
        schema=APP_SCHEMA,
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_policy_chunks_search_vector", table_name="policy_chunks", schema=APP_SCHEMA)
    op.drop_column("policy_chunks", "search_vector", schema=APP_SCHEMA)
    op.drop_column("policy_chunks", "embedding", schema=APP_SCHEMA)
    # I keep the vector extension installed because it may be shared by other schemas.
