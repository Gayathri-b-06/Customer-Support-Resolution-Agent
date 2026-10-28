"""Queries used by the evidence service."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.models import Ticket, TicketEvidence


def lock_customer_ticket(session: Session, ticket_id: UUID, customer_id: UUID) -> Ticket | None:
    statement = (
        select(Ticket)
        .where(Ticket.id == ticket_id, Ticket.customer_id == customer_id)
        .with_for_update()
    )
    return session.scalar(statement)


def count_photos_for_ticket(session: Session, ticket_id: UUID) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(TicketEvidence)
            .where(TicketEvidence.ticket_id == ticket_id, TicketEvidence.kind == "photo")
        )
        or 0
    )
