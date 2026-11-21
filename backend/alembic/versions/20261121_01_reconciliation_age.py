"""Add first reconciliation timestamp and the approved age parameter.

Revision ID: 20261121_01
Revises: 20261120_01
Create Date: 2026-11-21
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261121_01"
down_revision: str | None = "20261120_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "refund_operations",
        sa.Column("reconciliation_started_at", sa.DateTime(timezone=True), nullable=True),
        schema="app",
    )
    op.add_column(
        "refund_operations",
        sa.Column("reconciliation_escalated_at", sa.DateTime(timezone=True), nullable=True),
        schema="app",
    )
    op.execute(
        "UPDATE app.refund_operations "
        "SET reconciliation_started_at = updated_at "
        "WHERE status IN ('unknown', 'pending_reconciliation')"
    )
    op.execute(
        "UPDATE app.policy_documents "
        "SET rule_params = rule_params || "
        "jsonb_build_object('reconciliation_max_age_hours', 24) "
        "WHERE NOT (rule_params ? 'reconciliation_max_age_hours')"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE app.policy_documents "
        "SET rule_params = rule_params - 'reconciliation_max_age_hours'"
    )
    op.drop_column("refund_operations", "reconciliation_started_at", schema="app")
    op.drop_column("refund_operations", "reconciliation_escalated_at", schema="app")
