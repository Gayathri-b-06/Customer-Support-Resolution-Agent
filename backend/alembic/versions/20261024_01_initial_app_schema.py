"""Create the initial application schema.

Revision ID: 20261024_01
Revises:
Create Date: 2026-10-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261024_01"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_SCHEMA = "app"
UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())
TIMESTAMPTZ = postgresql.TIMESTAMP(timezone=True)


def _id_column() -> sa.Column[object]:
    return sa.Column(
        "id",
        UUID,
        primary_key=True,
        nullable=False,
        server_default=sa.text("gen_random_uuid()"),
    )


def _created_at_column() -> sa.Column[object]:
    return sa.Column(
        "created_at", TIMESTAMPTZ, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")
    )


def _updated_at_column() -> sa.Column[object]:
    return sa.Column(
        "updated_at", TIMESTAMPTZ, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")
    )


def upgrade() -> None:
    op.create_table(
        "users",
        _id_column(),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint("role IN ('customer', 'reviewer')", name="ck_users_role"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "customers",
        _id_column(),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(["user_id"], ["app.users.id"]),
        sa.UniqueConstraint("user_id", name="uq_customers_user_id"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "orders",
        _id_column(),
        sa.Column("display_id", sa.String(length=64), nullable=False),
        sa.Column("customer_id", UUID, nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("shipment_status", sa.Text(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("paid_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("purchased_at", TIMESTAMPTZ, nullable=False),
        sa.Column("delivered_at", TIMESTAMPTZ, nullable=True),
        sa.Column("estimated_delivery", TIMESTAMPTZ, nullable=True),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint(
            "status IN ('processing', 'shipped', 'delivered', 'cancelled')", name="ck_orders_status"
        ),
        sa.CheckConstraint(
            "shipment_status IN ('processing', 'in_transit', 'delivered')",
            name="ck_orders_shipment_status",
        ),
        sa.CheckConstraint("currency = 'INR'", name="ck_orders_currency"),
        sa.ForeignKeyConstraint(["customer_id"], ["app.customers.id"]),
        sa.UniqueConstraint("display_id", name="uq_orders_display_id"),
        schema=APP_SCHEMA,
    )
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"], schema=APP_SCHEMA)
    op.create_table(
        "order_items",
        _id_column(),
        sa.Column("order_id", UUID, nullable=False),
        sa.Column("product_name", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("paid_amount_minor", sa.BigInteger(), nullable=False),
        _created_at_column(),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        sa.ForeignKeyConstraint(["order_id"], ["app.orders.id"]),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "returns",
        _id_column(),
        sa.Column("order_id", UUID, nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("requested_at", TIMESTAMPTZ, nullable=True),
        sa.Column("received_at", TIMESTAMPTZ, nullable=True),
        sa.Column("inspection_status", sa.Text(), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint(
            "status IN ('not_requested', 'in_transit', 'received', 'unknown')",
            name="ck_returns_status",
        ),
        sa.CheckConstraint(
            "inspection_status IN ('not_inspected', 'passed', 'failed', 'unknown')",
            name="ck_returns_inspection_status",
        ),
        sa.ForeignKeyConstraint(["order_id"], ["app.orders.id"]),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "tickets",
        _id_column(),
        sa.Column("display_id", sa.String(length=64), nullable=False),
        sa.Column("customer_id", UUID, nullable=False),
        sa.Column("order_id", UUID, nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint(
            "category IN ('order_status', 'refund_request', 'damaged_item')",
            name="ck_tickets_category",
        ),
        sa.CheckConstraint(
            "status IN ('received', 'investigating', 'needs_information', 'awaiting_review', "
            "'processing', 'being_checked', 'resolved', 'not_approved', 'not_eligible', "
            "'waiting', 'escalated', 'failed')",
            name="ck_tickets_status",
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["app.customers.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["app.orders.id"]),
        sa.UniqueConstraint("display_id", name="uq_tickets_display_id"),
        schema=APP_SCHEMA,
    )
    op.create_index("ix_tickets_customer_id", "tickets", ["customer_id"], schema=APP_SCHEMA)
    op.create_table(
        "ticket_evidence",
        _id_column(),
        sa.Column("ticket_id", UUID, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        _created_at_column(),
        sa.CheckConstraint("kind IN ('description', 'photo')", name="ck_ticket_evidence_kind"),
        sa.ForeignKeyConstraint(["ticket_id"], ["app.tickets.id"]),
        sa.UniqueConstraint("storage_key", name="uq_ticket_evidence_storage_key"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "messages",
        _id_column(),
        sa.Column("ticket_id", UUID, nullable=False),
        sa.Column("sender_role", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("card_type", sa.Text(), nullable=True),
        sa.Column("card_payload", JSONB, nullable=True),
        sa.Column("attachment_id", UUID, nullable=True),
        _created_at_column(),
        sa.CheckConstraint(
            "sender_role IN ('customer', 'agent', 'system')", name="ck_messages_sender_role"
        ),
        sa.ForeignKeyConstraint(["ticket_id"], ["app.tickets.id"]),
        sa.ForeignKeyConstraint(["attachment_id"], ["app.ticket_evidence.id"]),
        schema=APP_SCHEMA,
    )
    op.create_index(
        "ix_messages_ticket_id_created_at",
        "messages",
        ["ticket_id", "created_at"],
        schema=APP_SCHEMA,
    )
    op.create_table(
        "ticket_notes",
        _id_column(),
        sa.Column("ticket_id", UUID, nullable=False),
        sa.Column("author_id", UUID, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        _created_at_column(),
        sa.CheckConstraint("kind IN ('note', 'handled_manually')", name="ck_ticket_notes_kind"),
        sa.ForeignKeyConstraint(["ticket_id"], ["app.tickets.id"]),
        sa.ForeignKeyConstraint(["author_id"], ["app.users.id"]),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "workflow_runs",
        _id_column(),
        sa.Column("ticket_id", UUID, nullable=False),
        sa.Column("thread_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", TIMESTAMPTZ, nullable=True),
        sa.Column("completed_at", TIMESTAMPTZ, nullable=True),
        sa.Column("metrics", JSONB, nullable=True),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint(
            "status IN ('accepted', 'running', 'waiting_for_approval', "
            "'waiting_for_customer_info', 'completed', 'failed', "
            "'awaiting_reconciliation', 'escalated')",
            name="ck_workflow_runs_status",
        ),
        sa.ForeignKeyConstraint(["ticket_id"], ["app.tickets.id"]),
        sa.UniqueConstraint("thread_id", name="uq_workflow_runs_thread_id"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "policy_documents",
        _id_column(),
        sa.Column("document_key", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("effective_from", TIMESTAMPTZ, nullable=False),
        sa.Column("effective_to", TIMESTAMPTZ, nullable=True),
        sa.Column("source_uri", sa.Text(), nullable=True),
        sa.Column("rule_params", JSONB, nullable=False),
        _created_at_column(),
        sa.CheckConstraint(
            "category IN ('order_status', 'refund_request', 'damaged_item')",
            name="ck_policy_documents_category",
        ),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "policy_chunks",
        _id_column(),
        sa.Column("document_id", UUID, nullable=False),
        sa.Column("section_ref", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata", JSONB, nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(["document_id"], ["app.policy_documents.id"]),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "action_proposals",
        _id_column(),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("action_type", sa.Text(), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint("amount_minor > 0", name="ck_action_proposals_amount_minor"),
        sa.CheckConstraint("currency = 'INR'", name="ck_action_proposals_currency"),
        sa.ForeignKeyConstraint(["run_id"], ["app.workflow_runs.id"]),
        schema=APP_SCHEMA,
    )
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
    op.create_table(
        "approvals",
        _id_column(),
        sa.Column("proposal_id", UUID, nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reviewer_id", UUID, nullable=True),
        sa.Column("decision", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("expires_at", TIMESTAMPTZ, nullable=False),
        sa.Column("decided_at", TIMESTAMPTZ, nullable=True),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'superseded')",
            name="ck_approvals_status",
        ),
        sa.CheckConstraint(
            "decision IS NULL OR decision IN ('approve', 'reject')", name="ck_approvals_decision"
        ),
        sa.ForeignKeyConstraint(["proposal_id"], ["app.action_proposals.id"]),
        sa.ForeignKeyConstraint(["reviewer_id"], ["app.users.id"]),
        schema=APP_SCHEMA,
    )
    op.create_index(
        "uq_approvals_pending_proposal",
        "approvals",
        ["proposal_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "refund_operations",
        _id_column(),
        sa.Column("order_id", UUID, nullable=False),
        sa.Column("return_id", UUID, nullable=False),
        sa.Column("proposal_id", UUID, nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("provider_reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint("amount_minor > 0", name="ck_refund_operations_amount_minor"),
        sa.CheckConstraint("currency = 'INR'", name="ck_refund_operations_currency"),
        sa.CheckConstraint(
            "status IN ('created', 'reserved', 'submitted', 'processing', 'succeeded', "
            "'failed', 'unknown', 'pending_reconciliation', 'cancelled')",
            name="ck_refund_operations_status",
        ),
        sa.ForeignKeyConstraint(["order_id"], ["app.orders.id"]),
        sa.ForeignKeyConstraint(["return_id"], ["app.returns.id"]),
        sa.ForeignKeyConstraint(["proposal_id"], ["app.action_proposals.id"]),
        sa.UniqueConstraint("idempotency_key", name="uq_refund_operations_idempotency_key"),
        schema=APP_SCHEMA,
    )
    op.create_index(
        "uq_refund_operations_active_return",
        "refund_operations",
        ["return_id"],
        unique=True,
        postgresql_where=sa.text("status NOT IN ('failed', 'cancelled')"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "audit_events",
        _id_column(),
        sa.Column("run_id", UUID, nullable=True),
        sa.Column("ticket_id", UUID, nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("redacted_payload", JSONB, nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(["run_id"], ["app.workflow_runs.id"]),
        sa.ForeignKeyConstraint(["ticket_id"], ["app.tickets.id"]),
        schema=APP_SCHEMA,
    )
    op.create_index(
        "ix_audit_events_run_id_created_at",
        "audit_events",
        ["run_id", "created_at"],
        schema=APP_SCHEMA,
    )


def downgrade() -> None:
    op.drop_index("ix_audit_events_run_id_created_at", table_name="audit_events", schema=APP_SCHEMA)
    op.drop_table("audit_events", schema=APP_SCHEMA)
    op.drop_index(
        "uq_refund_operations_active_return", table_name="refund_operations", schema=APP_SCHEMA
    )
    op.drop_table("refund_operations", schema=APP_SCHEMA)
    op.drop_index("uq_approvals_pending_proposal", table_name="approvals", schema=APP_SCHEMA)
    op.drop_table("approvals", schema=APP_SCHEMA)
    op.execute("DROP TRIGGER trg_action_proposals_payload_immutable ON app.action_proposals")
    op.execute("DROP FUNCTION app.prevent_action_proposal_payload_change()")
    op.drop_table("action_proposals", schema=APP_SCHEMA)
    op.drop_table("policy_chunks", schema=APP_SCHEMA)
    op.drop_table("policy_documents", schema=APP_SCHEMA)
    op.drop_table("workflow_runs", schema=APP_SCHEMA)
    op.drop_table("ticket_notes", schema=APP_SCHEMA)
    op.drop_index("ix_messages_ticket_id_created_at", table_name="messages", schema=APP_SCHEMA)
    op.drop_table("messages", schema=APP_SCHEMA)
    op.drop_table("ticket_evidence", schema=APP_SCHEMA)
    op.drop_index("ix_tickets_customer_id", table_name="tickets", schema=APP_SCHEMA)
    op.drop_table("tickets", schema=APP_SCHEMA)
    op.drop_table("returns", schema=APP_SCHEMA)
    op.drop_table("order_items", schema=APP_SCHEMA)
    op.drop_index("ix_orders_customer_id", table_name="orders", schema=APP_SCHEMA)
    op.drop_table("orders", schema=APP_SCHEMA)
    op.drop_table("customers", schema=APP_SCHEMA)
    op.drop_table("users", schema=APP_SCHEMA)
    op.execute("DROP SCHEMA app")
