"""Ticket and evidence queries; every customer query carries an owner filter."""

from uuid import UUID

from sqlalchemy import Numeric, case, cast, func, select
from sqlalchemy.orm import Session

from app.db.models.models import Ticket, TicketEvidence

SEEDED_TICKET_NUMBER_FLOOR = 117


def list_for_customer(
    session: Session, customer_id: UUID, limit: int, offset: int, status: str | None
) -> tuple[list[Ticket], int]:
    filters = [Ticket.customer_id == customer_id]
    if status is not None:
        filters.append(Ticket.status == status)
    total = session.scalar(select(func.count()).select_from(Ticket).where(*filters)) or 0
    rows = session.scalars(
        select(Ticket)
        .where(*filters)
        .order_by(Ticket.created_at.desc(), Ticket.display_id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


def evidence_counts_for_ticket(session: Session, ticket_id: UUID) -> dict[str, int]:
    rows = session.execute(
        select(TicketEvidence.kind, func.count())
        .where(TicketEvidence.ticket_id == ticket_id)
        .group_by(TicketEvidence.kind)
    )
    return {kind: count for kind, count in rows}


def highest_numeric_display_id(session: Session) -> int:
    numeric_suffix = case(
        (
            Ticket.display_id.op("~")("^TKT-[0-9]+$"),
            cast(func.substr(Ticket.display_id, 5), Numeric(precision=60, scale=0)),
        ),
        else_=None,
    )
    highest = session.scalar(select(func.max(numeric_suffix)))
    return max(SEEDED_TICKET_NUMBER_FLOOR, int(highest or 0))
