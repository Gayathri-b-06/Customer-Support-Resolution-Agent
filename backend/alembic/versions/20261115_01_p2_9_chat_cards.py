"""Add source links for damage descriptions and idempotent workflow cards.

Revision ID: 20261115_01
Revises: 20261114_01
Create Date: 2026-11-15
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261115_01"
down_revision: str | None = "20261114_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_SCHEMA = "app"


def upgrade() -> None:
    op.add_column(
        "ticket_evidence",
        sa.Column("source_message_id", sa.Uuid(), nullable=True),
        schema=APP_SCHEMA,
    )
    op.create_foreign_key(
        "fk_ticket_evidence_source_message_id_messages",
        "ticket_evidence",
        "messages",
        ["source_message_id"],
        ["id"],
        source_schema=APP_SCHEMA,
        referent_schema=APP_SCHEMA,
    )
    op.create_unique_constraint(
        "uq_ticket_evidence_source_message_id",
        "ticket_evidence",
        ["source_message_id"],
        schema=APP_SCHEMA,
    )
    op.add_column(
        "messages",
        sa.Column("workflow_key", sa.Text(), nullable=True),
        schema=APP_SCHEMA,
    )
    op.create_unique_constraint(
        "uq_messages_workflow_key",
        "messages",
        ["workflow_key"],
        schema=APP_SCHEMA,
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_messages_workflow_key", "messages", schema=APP_SCHEMA, type_="unique"
    )
    op.drop_column("messages", "workflow_key", schema=APP_SCHEMA)
    op.drop_constraint(
        "uq_ticket_evidence_source_message_id",
        "ticket_evidence",
        schema=APP_SCHEMA,
        type_="unique",
    )
    op.drop_constraint(
        "fk_ticket_evidence_source_message_id_messages",
        "ticket_evidence",
        schema=APP_SCHEMA,
        type_="foreignkey",
    )
    op.drop_column("ticket_evidence", "source_message_id", schema=APP_SCHEMA)
