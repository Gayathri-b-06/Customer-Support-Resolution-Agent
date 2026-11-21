"""Read and update message-related rows without applying business decisions."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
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


def insert_workflow_card_message(
    session: Session,
    *,
    ticket_id: UUID,
    body: str,
    card_type: str,
    card_payload: dict[str, object],
    workflow_key: str,
    created_at: datetime,
) -> tuple[Message, bool]:
    """Insert once per workflow key and return the existing row on a retry."""
    statement = (
        insert(Message)
        .values(
            ticket_id=ticket_id,
            sender_role="agent",
            body=body,
            card_type=card_type,
            card_payload=card_payload,
            workflow_key=workflow_key,
            created_at=created_at,
        )
        .on_conflict_do_nothing(constraint="uq_messages_workflow_key")
        .returning(Message.id)
    )
    inserted_id = session.scalar(statement)
    if inserted_id is None:
        existing = session.scalar(
            select(Message).where(Message.workflow_key == workflow_key)
        )
        if existing is None:
            raise RuntimeError("workflow card conflict row is unavailable")
        return existing, False
    inserted = session.get(Message, inserted_id)
    if inserted is None:
        raise RuntimeError("inserted workflow card row is unavailable")
    return inserted, True


def insert_workflow_system_message(
    session: Session,
    *,
    ticket_id: UUID,
    body: str,
    workflow_key: str,
    created_at: datetime,
) -> tuple[Message, bool]:
    statement = (
        insert(Message)
        .values(
            ticket_id=ticket_id,
            sender_role="system",
            body=body,
            card_type=None,
            card_payload=None,
            workflow_key=workflow_key,
            created_at=created_at,
        )
        .on_conflict_do_nothing(constraint="uq_messages_workflow_key")
        .returning(Message.id)
    )
    inserted_id = session.scalar(statement)
    if inserted_id is None:
        existing = session.scalar(select(Message).where(Message.workflow_key == workflow_key))
        if existing is None:
            raise RuntimeError("workflow message conflict row is unavailable")
        return existing, False
    inserted = session.get(Message, inserted_id)
    if inserted is None:
        raise RuntimeError("inserted workflow message row is unavailable")
    return inserted, True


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
