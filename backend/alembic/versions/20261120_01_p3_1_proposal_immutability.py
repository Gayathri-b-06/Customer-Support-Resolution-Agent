"""Extend database protection to all material proposal fields.

Revision ID: 20261120_01
Revises: 20261115_01
Create Date: 2026-11-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261120_01"
down_revision: str | None = "20261115_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP TRIGGER trg_action_proposals_payload_immutable ON app.action_proposals")
    op.execute("DROP FUNCTION app.prevent_action_proposal_payload_change()")
    op.execute(
        """
        CREATE FUNCTION app.prevent_action_proposal_payload_change()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.payload IS DISTINCT FROM OLD.payload
               OR NEW.payload_hash IS DISTINCT FROM OLD.payload_hash
               OR NEW.action_type IS DISTINCT FROM OLD.action_type
               OR NEW.amount_minor IS DISTINCT FROM OLD.amount_minor
               OR NEW.currency IS DISTINCT FROM OLD.currency THEN
                RAISE EXCEPTION 'action proposal material fields are immutable';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_action_proposals_payload_immutable
        BEFORE UPDATE OF payload, payload_hash, action_type, amount_minor, currency
        ON app.action_proposals
        FOR EACH ROW
        EXECUTE FUNCTION app.prevent_action_proposal_payload_change();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_action_proposals_payload_immutable ON app.action_proposals")
    op.execute("DROP FUNCTION app.prevent_action_proposal_payload_change()")
    op.execute(
        """
        CREATE FUNCTION app.prevent_action_proposal_payload_change()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.payload IS DISTINCT FROM OLD.payload
               OR NEW.payload_hash IS DISTINCT FROM OLD.payload_hash THEN
                RAISE EXCEPTION 'action proposal payload is immutable';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_action_proposals_payload_immutable
        BEFORE UPDATE OF payload, payload_hash ON app.action_proposals
        FOR EACH ROW
        EXECUTE FUNCTION app.prevent_action_proposal_payload_change();
        """
    )
