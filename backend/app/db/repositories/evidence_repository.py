"""Queries used by the evidence service."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.models import Ticket, TicketEvidence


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
