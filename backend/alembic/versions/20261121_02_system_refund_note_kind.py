"""Allow the distinct system-written refund confirmation note kind.

Revision ID: 20261121_02
Revises: 20261121_01
Create Date: 2026-11-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261121_02"
down_revision: str | None = "20261121_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_ticket_notes_kind", "ticket_notes", schema="app", type_="check")
    op.create_check_constraint(
        "ck_ticket_notes_kind",
        "ticket_notes",
        "kind IN ('note', 'handled_manually', 'system_refund_confirmed')",
        schema="app",
    )


def downgrade() -> None:
    # I map this system-only kind to the legacy generic note before restoring the old check.
    op.execute(
        "UPDATE app.ticket_notes SET kind = 'note' "
        "WHERE kind = 'system_refund_confirmed'"
    )
    op.drop_constraint("ck_ticket_notes_kind", "ticket_notes", schema="app", type_="check")
    op.create_check_constraint(
        "ck_ticket_notes_kind",
        "ticket_notes",
        "kind IN ('note', 'handled_manually')",
        schema="app",
    )
