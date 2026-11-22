"""Query-only access to append-only audit timeline rows."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.models import AuditEvent, Ticket, WorkflowRun


def count_for_run(session: Session, run_id: UUID, *, customer_id: UUID | None = None) -> int:
    statement = select(func.count()).select_from(AuditEvent).where(AuditEvent.run_id == run_id)
    if customer_id is not None:
        statement = statement.join(WorkflowRun, WorkflowRun.id == AuditEvent.run_id).join(
            Ticket, Ticket.id == WorkflowRun.ticket_id
        ).where(Ticket.customer_id == customer_id)
    return session.scalar(statement) or 0


def page_for_run(
    session: Session,
    run_id: UUID,
    limit: int,
    offset: int,
    *,
    customer_id: UUID | None = None,
) -> tuple[AuditEvent, ...]:
    statement = select(AuditEvent).where(AuditEvent.run_id == run_id)
    if customer_id is not None:
        statement = statement.join(WorkflowRun, WorkflowRun.id == AuditEvent.run_id).join(
            Ticket, Ticket.id == WorkflowRun.ticket_id
        ).where(Ticket.customer_id == customer_id)
    statement = statement.order_by(AuditEvent.created_at, AuditEvent.id).limit(limit).offset(offset)
    return tuple(session.scalars(statement))


def run_ticket_id(session: Session, run_id: UUID) -> UUID | None:
    return session.scalar(select(WorkflowRun.ticket_id).where(WorkflowRun.id == run_id))


def customer_run_exists(session: Session, run_id: UUID, customer_id: UUID) -> bool:
    statement = (
        select(WorkflowRun.id)
        .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
        .where(WorkflowRun.id == run_id, Ticket.customer_id == customer_id)
    )
    return session.scalar(statement) is not None
