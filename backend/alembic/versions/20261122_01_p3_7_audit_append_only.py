"""Protect audit history from updates and deletes."""

from alembic import op

revision = "20261122_01"
down_revision = "20261121_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION app.prevent_audit_event_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit events are append-only';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_events_append_only
        BEFORE UPDATE OR DELETE ON app.audit_events
        FOR EACH ROW
        EXECUTE FUNCTION app.prevent_audit_event_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_append_only ON app.audit_events")
    op.execute("DROP FUNCTION IF EXISTS app.prevent_audit_event_mutation()")
