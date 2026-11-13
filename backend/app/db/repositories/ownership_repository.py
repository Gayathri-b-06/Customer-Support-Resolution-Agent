"""Database queries that include the signed-in customer's ownership filter."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import Message, Order, Ticket, TicketEvidence


def get_order_for_customer(
    session: Session, display_id: str, customer_id: UUID
) -> Order | None:
    statement = select(Order).where(
        Order.display_id.collate("C") == display_id,
        Order.customer_id == customer_id,
    )
    return session.scalar(statement)


def get_order_for_customer_context(
    session: Session, order_id: UUID, ticket_id: UUID, customer_id: UUID
) -> Order | None:
    statement = (
        select(Order)
        .join(Ticket, Ticket.order_id == Order.id)
        .where(
            Order.id == order_id,
            Order.customer_id == customer_id,
            Ticket.id == ticket_id,
            Ticket.customer_id == customer_id,
        )
    )
    return session.scalar(statement)


def get_ticket_for_customer_context(
    session: Session, ticket_id: UUID, order_id: UUID, customer_id: UUID
) -> Ticket | None:
    statement = (
        select(Ticket)
        .join(Order, Ticket.order_id == Order.id)
        .where(
            Ticket.id == ticket_id,
            Ticket.order_id == order_id,
            Ticket.customer_id == customer_id,
            Order.customer_id == customer_id,
        )
    )
    return session.scalar(statement)


def get_ticket_for_customer(
    session: Session, display_id: str, customer_id: UUID
) -> Ticket | None:
    statement = select(Ticket).where(
        Ticket.display_id.collate("C") == display_id,
        Ticket.customer_id == customer_id,
    )
    return session.scalar(statement)


def get_order_for_customer_ticket(
    session: Session, ticket_display_id: str, customer_id: UUID
) -> Order | None:
    statement = (
        select(Order)
        .join(Ticket, Ticket.order_id == Order.id)
        .where(
            Ticket.display_id.collate("C") == ticket_display_id,
            Ticket.customer_id == customer_id,
            Order.customer_id == customer_id,
        )
    )
    return session.scalar(statement)


def get_evidence_for_customer_ticket(
    session: Session,
    ticket_display_id: str,
    customer_id: UUID,
    evidence_id: UUID,
) -> TicketEvidence | None:
    statement = (
        select(TicketEvidence)
        .join(Ticket, Ticket.id == TicketEvidence.ticket_id)
        .where(
            Ticket.display_id.collate("C") == ticket_display_id,
            Ticket.customer_id == customer_id,
            TicketEvidence.id == evidence_id,
        )
    )
    return session.scalar(statement)


def list_messages_for_ticket(session: Session, ticket_id: UUID) -> tuple[Message, ...]:
    statement = select(Message).where(Message.ticket_id == ticket_id).order_by(Message.created_at)
    return tuple(session.scalars(statement))
