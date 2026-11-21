"""Query-only operations for refund execution and balance checks."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import ActionProposal, RefundOperation, Ticket, WorkflowRun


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
        statement = statement.with_for_update()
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
