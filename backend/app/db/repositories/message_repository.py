"""Read and update message-related rows without applying business decisions."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models.models import Message, Ticket


def list_for_ticket(
    session: Session, ticket_id: UUID, limit: int, offset: int
) -> tuple[list[Message], int]:
    total = session.scalar(
        select(func.count()).select_from(Message).where(Message.ticket_id == ticket_id)
    ) or 0
    # UUID order is a stable tie-break for equal timestamps, but it is not chronological.
    messages = session.scalars(
        select(Message)
        .where(Message.ticket_id == ticket_id)
        .order_by(Message.created_at, Message.id)
        .limit(limit)
        .offset(offset)
    )
    return list(messages), total


def all_for_ticket(session: Session, ticket_id: UUID) -> tuple[Message, ...]:
    """Read the current ticket's complete conversation in stable oldest-first order."""
    statement = (
        select(Message)
        .where(Message.ticket_id == ticket_id)
        .order_by(Message.created_at, Message.id)
    )
    return tuple(session.scalars(statement))


def advance_ticket_updated_at(
    session: Session,
    ticket_id: UUID,
    updated_at: datetime,
    customer_id: UUID | None = None,
) -> bool:
    conditions = [Ticket.id == ticket_id]
    if customer_id is not None:
        conditions.append(Ticket.customer_id == customer_id)
    updated_id = session.scalar(
        update(Ticket)
        .where(*conditions)
        .values(updated_at=func.greatest(Ticket.updated_at, updated_at))
        .returning(Ticket.id)
    )
    return updated_id is not None
