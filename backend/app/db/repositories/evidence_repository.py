"""Queries used by the evidence service."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models.models import Message, Ticket, TicketEvidence


@dataclass(frozen=True)
class EvidenceMetadata:
    id: UUID
    kind: str
    original_name: str
    content_type: str
    size_bytes: int
    created_at: datetime


def lock_customer_ticket(session: Session, ticket_id: UUID, customer_id: UUID) -> Ticket | None:
    statement = (
        select(Ticket)
        .where(Ticket.id == ticket_id, Ticket.customer_id == customer_id)
        .with_for_update()
    )
    return session.scalar(statement)


def lock_customer_ticket_by_display_id(
    session: Session, ticket_display_id: str, customer_id: UUID
) -> Ticket | None:
    statement = (
        select(Ticket)
        .where(Ticket.display_id == ticket_display_id, Ticket.customer_id == customer_id)
        .with_for_update()
    )
    return session.scalar(statement)


def customer_message_for_ticket(
    session: Session, ticket_id: UUID, message_id: UUID
) -> Message | None:
    statement = select(Message).where(
        Message.id == message_id,
        Message.ticket_id == ticket_id,
        Message.sender_role == "customer",
    )
    return session.scalar(statement)


def save_description_for_message(
    session: Session,
    *,
    ticket_id: UUID,
    message: Message,
    storage_key: str,
    size_bytes: int,
    sha256: str,
) -> tuple[TicketEvidence, bool]:
    """Create a description evidence row once for its source customer message."""
    statement = (
        insert(TicketEvidence)
        .values(
            ticket_id=ticket_id,
            source_message_id=message.id,
            kind="description",
            storage_key=storage_key,
            original_name="Customer description",
            content_type="text/plain",
            size_bytes=size_bytes,
            sha256=sha256,
            created_at=message.created_at,
        )
        .on_conflict_do_nothing(constraint="uq_ticket_evidence_source_message_id")
        .returning(TicketEvidence.id)
    )
    evidence_id = session.scalar(statement)
    if evidence_id is None:
        existing = session.scalar(
            select(TicketEvidence).where(
                TicketEvidence.ticket_id == ticket_id,
                TicketEvidence.source_message_id == message.id,
                TicketEvidence.kind == "description",
            )
        )
        if existing is None:
            raise RuntimeError("description evidence conflict row is unavailable")
        return existing, False
    evidence = session.get(TicketEvidence, evidence_id)
    if evidence is None:
        raise RuntimeError("inserted description evidence row is unavailable")
    return evidence, True


def count_photos_for_ticket(session: Session, ticket_id: UUID) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(TicketEvidence)
            .where(TicketEvidence.ticket_id == ticket_id, TicketEvidence.kind == "photo")
        )
        or 0
    )


def list_metadata_for_ticket(
    session: Session, ticket_id: UUID, limit: int, offset: int
) -> tuple[tuple[EvidenceMetadata, ...], int]:
    statement = (
        select(
            TicketEvidence.id,
            TicketEvidence.kind,
            TicketEvidence.original_name,
            TicketEvidence.content_type,
            TicketEvidence.size_bytes,
            TicketEvidence.created_at,
        )
        .where(TicketEvidence.ticket_id == ticket_id)
        .order_by(TicketEvidence.created_at.asc(), TicketEvidence.id.asc())
        .limit(limit)
        .offset(offset)
    )
    rows = tuple(EvidenceMetadata(*row) for row in session.execute(statement).tuples())
    total = (
        session.scalar(
            select(func.count())
            .select_from(TicketEvidence)
            .where(TicketEvidence.ticket_id == ticket_id)
        )
        or 0
    )
    return rows, total
