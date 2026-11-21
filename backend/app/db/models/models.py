"""Typed SQLAlchemy mappings for the application-owned PostgreSQL tables."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from app.db.base import Base


class Vector2048(UserDefinedType[str]):
    """PostgreSQL pgvector column type without a runtime Python dependency."""

    cache_ok = True

    def get_col_spec(self, **kw: object) -> str:
        return "vector(2048)"


def _uuid_column() -> Mapped[UUID]:
    return mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )


def _created_at_column() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )


def _updated_at_column() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=text("CURRENT_TIMESTAMP"),
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('customer', 'reviewer')", name="ck_users_role"),
    )

    id: Mapped[UUID] = _uuid_column()
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[UUID] = _uuid_column()
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app.users.id"), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('processing', 'shipped', 'delivered', 'cancelled')",
            name="ck_orders_status",
        ),
        CheckConstraint(
            "shipment_status IN ('processing', 'in_transit', 'delivered')",
            name="ck_orders_shipment_status",
        ),
        CheckConstraint("currency = 'INR'", name="ck_orders_currency"),
        Index("ix_orders_customer_id", "customer_id"),
    )

    id: Mapped[UUID] = _uuid_column()
    display_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    customer_id: Mapped[UUID] = mapped_column(ForeignKey("app.customers.id"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    shipment_status: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    paid_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purchased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estimated_delivery: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_order_items_quantity"),)

    id: Mapped[UUID] = _uuid_column()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("app.orders.id"), nullable=False)
    product_name: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False)
    paid_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = _created_at_column()


class Return(Base):
    __tablename__ = "returns"
    __table_args__ = (
        CheckConstraint(
            "status IN ('not_requested', 'in_transit', 'received', 'unknown')",
            name="ck_returns_status",
        ),
        CheckConstraint(
            "inspection_status IN ('not_inspected', 'passed', 'failed', 'unknown')",
            name="ck_returns_inspection_status",
        ),
    )

    id: Mapped[UUID] = _uuid_column()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("app.orders.id"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    inspection_status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint(
            "category IN ('order_status', 'refund_request', 'damaged_item')",
            name="ck_tickets_category",
        ),
        CheckConstraint(
            "status IN ('received', 'investigating', 'needs_information', 'awaiting_review', "
            "'processing', 'being_checked', 'resolved', 'not_approved', 'not_eligible', "
            "'waiting', 'escalated', 'failed')",
            name="ck_tickets_status",
        ),
        Index("ix_tickets_customer_id", "customer_id"),
    )

    id: Mapped[UUID] = _uuid_column()
    display_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    customer_id: Mapped[UUID] = mapped_column(ForeignKey("app.customers.id"), nullable=False)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("app.orders.id"), nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class TicketEvidence(Base):
    __tablename__ = "ticket_evidence"
    __table_args__ = (
        CheckConstraint("kind IN ('description', 'photo')", name="ck_ticket_evidence_kind"),
    )

    id: Mapped[UUID] = _uuid_column()
    ticket_id: Mapped[UUID] = mapped_column(ForeignKey("app.tickets.id"), nullable=False)
    source_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("app.messages.id")
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    original_name: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = _created_at_column()


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(
            "sender_role IN ('customer', 'agent', 'system')", name="ck_messages_sender_role"
        ),
        Index("ix_messages_ticket_id_created_at", "ticket_id", "created_at"),
    )

    id: Mapped[UUID] = _uuid_column()
    ticket_id: Mapped[UUID] = mapped_column(ForeignKey("app.tickets.id"), nullable=False)
    sender_role: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    card_type: Mapped[str | None] = mapped_column(Text)
    card_payload: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    attachment_id: Mapped[UUID | None] = mapped_column(ForeignKey("app.ticket_evidence.id"))
    workflow_key: Mapped[str | None] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = _created_at_column()


class TicketNote(Base):
    __tablename__ = "ticket_notes"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('note', 'handled_manually', 'system_refund_confirmed')",
            name="ck_ticket_notes_kind",
        ),
    )

    id: Mapped[UUID] = _uuid_column()
    ticket_id: Mapped[UUID] = mapped_column(ForeignKey("app.tickets.id"), nullable=False)
    author_id: Mapped[UUID] = mapped_column(ForeignKey("app.users.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at_column()


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('accepted', 'running', 'waiting_for_approval', "
            "'waiting_for_customer_info', 'completed', 'failed', "
            "'awaiting_reconciliation', 'escalated')",
            name="ck_workflow_runs_status",
        ),
    )

    id: Mapped[UUID] = _uuid_column()
    ticket_id: Mapped[UUID] = mapped_column(ForeignKey("app.tickets.id"), nullable=False)
    thread_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metrics: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class PolicyDocument(Base):
    __tablename__ = "policy_documents"
    __table_args__ = (
        CheckConstraint(
            "category IN ('order_status', 'refund_request', 'damaged_item')",
            name="ck_policy_documents_category",
        ),
    )

    id: Mapped[UUID] = _uuid_column()
    document_key: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_uri: Mapped[str | None] = mapped_column(Text)
    rule_params: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _created_at_column()


class PolicyChunk(Base):
    __tablename__ = "policy_chunks"

    id: Mapped[UUID] = _uuid_column()
    document_id: Mapped[UUID] = mapped_column(ForeignKey("app.policy_documents.id"), nullable=False)
    section_ref: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_metadata: Mapped[dict[str, object] | None] = mapped_column("metadata", JSONB)
    embedding: Mapped[str | None] = mapped_column(Vector2048(), nullable=True)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english'::regconfig, content)", persisted=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = _created_at_column()


class ActionProposal(Base):
    __tablename__ = "action_proposals"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_action_proposals_amount_minor"),
        CheckConstraint("currency = 'INR'", name="ck_action_proposals_currency"),
    )

    id: Mapped[UUID] = _uuid_column()
    run_id: Mapped[UUID] = mapped_column(ForeignKey("app.workflow_runs.id"), nullable=False)
    action_type: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'superseded')",
            name="ck_approvals_status",
        ),
        CheckConstraint(
            "decision IS NULL OR decision IN ('approve', 'reject')", name="ck_approvals_decision"
        ),
    )

    id: Mapped[UUID] = _uuid_column()
    proposal_id: Mapped[UUID] = mapped_column(ForeignKey("app.action_proposals.id"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey("app.users.id"))
    decision: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class RefundOperation(Base):
    __tablename__ = "refund_operations"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_refund_operations_amount_minor"),
        CheckConstraint("currency = 'INR'", name="ck_refund_operations_currency"),
        CheckConstraint(
            "status IN ('created', 'reserved', 'submitted', 'processing', 'succeeded', "
            "'failed', 'unknown', 'pending_reconciliation', 'cancelled')",
            name="ck_refund_operations_status",
        ),
        Index(
            "uq_refund_operations_active_return",
            "return_id",
            unique=True,
            postgresql_where=text("status NOT IN ('failed', 'cancelled')"),
        ),
    )

    id: Mapped[UUID] = _uuid_column()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("app.orders.id"), nullable=False)
    return_id: Mapped[UUID] = mapped_column(ForeignKey("app.returns.id"), nullable=False)
    proposal_id: Mapped[UUID] = mapped_column(ForeignKey("app.action_proposals.id"), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    provider_reference: Mapped[str | None] = mapped_column(Text)
    reconciliation_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reconciliation_escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at_column()
    updated_at: Mapped[datetime] = _updated_at_column()


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_run_id_created_at", "run_id", "created_at"),)

    id: Mapped[UUID] = _uuid_column()
    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("app.workflow_runs.id"))
    ticket_id: Mapped[UUID | None] = mapped_column(ForeignKey("app.tickets.id"))
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    redacted_payload: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at_column()
