"""Query-only access to approval review records."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.db.models.models import (
    ActionProposal,
    Approval,
    Customer,
    Order,
    Ticket,
    User,
    WorkflowRun,
)


def get_user(session: Session, user_id: UUID) -> User | None:
    return session.get(User, user_id)


def get_approval(
    session: Session, approval_id: UUID, *, for_update: bool = False
) -> Approval | None:
    statement = select(Approval).where(Approval.id == approval_id)
    if for_update:
        # I refresh the locked row so a waiter sees the decision committed by
        # the reviewer who held this lock first.
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return session.scalar(statement)


def get_proposal(
    session: Session, proposal_id: UUID, *, for_update: bool = False
) -> ActionProposal | None:
    statement = select(ActionProposal).where(ActionProposal.id == proposal_id)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def get_run(
    session: Session, run_id: UUID, *, for_update: bool = False
) -> WorkflowRun | None:
    statement = select(WorkflowRun).where(WorkflowRun.id == run_id)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def get_ticket(
    session: Session, ticket_id: UUID, *, for_update: bool = False
) -> Ticket | None:
    statement = select(Ticket).where(Ticket.id == ticket_id)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def get_order(session: Session, order_id: UUID, *, for_update: bool = False) -> Order | None:
    statement = select(Order).where(Order.id == order_id)
    if for_update:
        statement = statement.with_for_update()
    return session.scalar(statement)


def get_customer_user_id(session: Session, customer_id: UUID) -> UUID | None:
    return session.scalar(select(Customer.user_id).where(Customer.id == customer_id))


def latest_rejection_reason_for_ticket(session: Session, ticket_id: UUID) -> str | None:
    statement = (
        select(Approval.reason)
        .join(ActionProposal, Approval.proposal_id == ActionProposal.id)
        .join(WorkflowRun, ActionProposal.run_id == WorkflowRun.id)
        .where(
            WorkflowRun.ticket_id == ticket_id,
            Approval.status == "rejected",
            Approval.decision == "reject",
            Approval.reason.is_not(None),
        )
        .order_by(Approval.decided_at.desc(), Approval.id.desc())
        .limit(1)
    )
    return session.scalar(statement)


def has_expired_approval_for_ticket(session: Session, ticket_id: UUID) -> bool:
    statement = (
        select(
            exists().where(
                Approval.proposal_id == ActionProposal.id,
                ActionProposal.run_id == WorkflowRun.id,
                WorkflowRun.ticket_id == ticket_id,
                Approval.status == "expired",
            )
        )
    )
    return bool(session.scalar(statement))


def expired_pending_ids(session: Session, now: datetime, limit: int) -> tuple[UUID, ...]:
    statement = (
        select(Approval.id)
        .where(Approval.status == "pending", Approval.expires_at <= now)
        .order_by(Approval.expires_at, Approval.id)
        .limit(limit)
    )
    return tuple(session.scalars(statement))
