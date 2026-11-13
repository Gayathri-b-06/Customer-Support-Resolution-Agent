"""Read verified eligibility inputs from the application database."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import (
    Order,
    OrderItem,
    PolicyDocument,
    RefundOperation,
    Return,
    Ticket,
    TicketEvidence,
)


def get_ticket(session: Session, display_id: str) -> Ticket | None:
    return session.scalar(select(Ticket).where(Ticket.display_id == display_id))


def get_order(session: Session, order_id: object) -> Order | None:
    return session.get(Order, order_id)


def list_order_items(session: Session, order_id: object) -> tuple[OrderItem, ...]:
    return tuple(session.scalars(select(OrderItem).where(OrderItem.order_id == order_id)))


def list_returns(session: Session, order_id: object) -> tuple[Return, ...]:
    return tuple(session.scalars(select(Return).where(Return.order_id == order_id)))


def list_ticket_evidence(session: Session, ticket_id: object) -> tuple[TicketEvidence, ...]:
    statement = select(TicketEvidence).where(TicketEvidence.ticket_id == ticket_id)
    return tuple(session.scalars(statement))


def list_order_refund_operations(
    session: Session, order_id: object
) -> tuple[RefundOperation, ...]:
    return tuple(
        session.scalars(select(RefundOperation).where(RefundOperation.order_id == order_id))
    )


def list_returns_for_order(session: Session, order_id: object) -> tuple[Return, ...]:
    return tuple(session.scalars(select(Return).where(Return.order_id == order_id)))


def list_policy_versions(session: Session) -> tuple[PolicyDocument, ...]:
    return tuple(session.scalars(select(PolicyDocument)))
