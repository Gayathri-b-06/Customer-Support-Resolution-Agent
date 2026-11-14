"""Create the isolated schema used by LangGraph checkpoints.

Revision ID: 20261114_01
Revises: 20261113_01
Create Date: 2026-11-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261114_01"
down_revision: str | None = "20261113_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS langgraph")


def downgrade() -> None:
    # I retain this schema on downgrade so existing checkpoint history is not destroyed.
    pass
