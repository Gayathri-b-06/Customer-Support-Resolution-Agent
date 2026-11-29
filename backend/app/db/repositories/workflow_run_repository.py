"""Database queries for durable workflow runs."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import Ticket, WorkflowRun
from app.domain.enums import RunStatus

ACTIVE_RUN_STATUSES = (
    RunStatus.ACCEPTED.value,
    RunStatus.RUNNING.value,
    RunStatus.WAITING_FOR_APPROVAL.value,
    RunStatus.WAITING_FOR_CUSTOMER_INFO.value,
    RunStatus.AWAITING_RECONCILIATION.value,
)
RECOVERABLE_RUN_STATUSES = (RunStatus.ACCEPTED.value, RunStatus.RUNNING.value)


def lock_ticket_for_run(
    session: Session, ticket_id: UUID, customer_id: UUID
) -> Ticket | None:
    """Lock one owned ticket while deciding whether a run already exists."""
    return session.scalar(
        select(Ticket)
        .where(Ticket.id == ticket_id, Ticket.customer_id == customer_id)
        .with_for_update()
    )


def active_for_ticket(session: Session, ticket_id: UUID) -> WorkflowRun | None:
    return session.scalar(
        select(WorkflowRun)
        .where(
            WorkflowRun.ticket_id == ticket_id,
            WorkflowRun.status.in_(ACTIVE_RUN_STATUSES),
        )
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id)
        .limit(1)
    )


def create_run(session: Session, ticket_id: UUID, run_id: UUID) -> WorkflowRun:
    run = WorkflowRun(
        id=run_id,
        ticket_id=ticket_id,
        thread_id=str(run_id),
        status=RunStatus.ACCEPTED.value,
        metrics={},
    )
    session.add(run)
    session.flush()
    return run


def get_for_customer(
    session: Session, run_id: UUID, customer_id: UUID, *, for_update: bool = False
) -> tuple[WorkflowRun, Ticket] | None:
    statement = (
        select(WorkflowRun, Ticket)
        .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
        .where(WorkflowRun.id == run_id, Ticket.customer_id == customer_id)
    )
    if for_update:
        statement = statement.with_for_update(of=WorkflowRun)
    row = session.execute(statement).one_or_none()
    return (row[0], row[1]) if row is not None else None


def waiting_for_customer_ticket(
    session: Session, customer_id: UUID, ticket_display_id: str
) -> WorkflowRun | None:
    return session.scalar(
        select(WorkflowRun)
        .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
        .where(
            Ticket.customer_id == customer_id,
            Ticket.display_id == ticket_display_id,
            WorkflowRun.status == RunStatus.WAITING_FOR_CUSTOMER_INFO.value,
        )
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id)
        .limit(1)
    )


def get_by_id(session: Session, run_id: UUID, *, for_update: bool = False) -> WorkflowRun | None:
    statement = select(WorkflowRun).where(WorkflowRun.id == run_id)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def latest_for_ticket(session: Session, ticket_id: UUID) -> WorkflowRun | None:
    """Return the latest started run, with a stable ID tie-breaker."""
    return session.scalar(
        select(WorkflowRun)
        .where(WorkflowRun.ticket_id == ticket_id)
        .order_by(WorkflowRun.started_at.desc().nulls_last(), WorkflowRun.id.desc())
        .limit(1)
    )


def recoverable_ids(session: Session, limit: int) -> tuple[UUID, ...]:
    rows = session.scalars(
        select(WorkflowRun.id)
        .where(WorkflowRun.status.in_(RECOVERABLE_RUN_STATUSES))
        .order_by(WorkflowRun.created_at, WorkflowRun.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return tuple(rows)
