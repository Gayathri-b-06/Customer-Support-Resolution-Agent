"""Query-only operations for refund execution and balance checks."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import (
    ActionProposal,
    AuditEvent,
    RefundOperation,
    Return,
    Ticket,
    WorkflowRun,
)
from app.domain.enums import RefundOperationStatus

RECOVERABLE_REFUND_STATUSES = (
    RefundOperationStatus.SUBMITTED.value,
    RefundOperationStatus.PROCESSING.value,
    RefundOperationStatus.UNKNOWN.value,
    RefundOperationStatus.PENDING_RECONCILIATION.value,
)


def list_for_order(session: Session, order_id: UUID) -> tuple[RefundOperation, ...]:
    statement = select(RefundOperation).where(RefundOperation.order_id == order_id)
    return tuple(session.scalars(statement))


def for_proposal(
    session: Session, proposal_id: UUID, *, for_update: bool = False
) -> RefundOperation | None:
    statement = select(RefundOperation).where(RefundOperation.proposal_id == proposal_id)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def for_id(
    session: Session, operation_id: UUID, *, for_update: bool = False
) -> RefundOperation | None:
    statement = select(RefundOperation).where(RefundOperation.id == operation_id)
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return session.scalar(statement)


def ticket_for_operation(session: Session, operation_id: UUID) -> Ticket | None:
    statement = (
        select(Ticket)
        .join(WorkflowRun, WorkflowRun.ticket_id == Ticket.id)
        .join(ActionProposal, ActionProposal.run_id == WorkflowRun.id)
        .join(RefundOperation, RefundOperation.proposal_id == ActionProposal.id)
        .where(RefundOperation.id == operation_id)
    )
    return session.scalar(statement)


def ticket_has_refund_operation(session: Session, ticket_id: UUID) -> bool:
    """Return whether any persisted refund operation belongs to this ticket's runs."""
    statement = (
        select(RefundOperation.id)
        .join(ActionProposal, ActionProposal.id == RefundOperation.proposal_id)
        .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
        .where(WorkflowRun.ticket_id == ticket_id)
        .limit(1)
    )
    return session.scalar(statement) is not None


def recoverable_ids(session: Session, limit: int) -> tuple[UUID, ...]:
    statement = (
        select(RefundOperation.id)
        .where(RefundOperation.status.in_(RECOVERABLE_REFUND_STATUSES))
        .order_by(RefundOperation.updated_at, RefundOperation.id)
        .limit(limit)
    )
    return tuple(session.scalars(statement))


def succeeded_ticket_update_ids(session: Session, limit: int) -> tuple[UUID, ...]:
    statement = (
        select(RefundOperation.id)
        .join(ActionProposal, ActionProposal.id == RefundOperation.proposal_id)
        .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
        .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
        .where(
            RefundOperation.status == RefundOperationStatus.SUCCEEDED.value,
            Ticket.status.in_(("processing", "being_checked", "escalated")),
        )
        .order_by(RefundOperation.updated_at, RefundOperation.id)
        .limit(limit)
    )
    return tuple(session.scalars(statement))


def policy_context_for_operation(
    session: Session, operation_id: UUID
) -> tuple[RefundOperation, ActionProposal, WorkflowRun, Ticket] | None:
    statement = (
        select(RefundOperation, ActionProposal, WorkflowRun, Ticket)
        .join(ActionProposal, ActionProposal.id == RefundOperation.proposal_id)
        .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
        .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
        .where(RefundOperation.id == operation_id)
    )
    row = session.execute(statement).one_or_none()
    return (row[0], row[1], row[2], row[3]) if row is not None else None


def audit_event_exists(session: Session, operation_id: UUID, event_type: str) -> bool:
    statement = (
        select(AuditEvent.id)
        .join(ActionProposal, ActionProposal.run_id == AuditEvent.run_id)
        .join(RefundOperation, RefundOperation.proposal_id == ActionProposal.id)
        .where(RefundOperation.id == operation_id, AuditEvent.event_type == event_type)
        .limit(1)
    )
    return session.scalar(statement) is not None


def return_for_id(session: Session, return_id: UUID) -> Return | None:
    return session.get(Return, return_id)
