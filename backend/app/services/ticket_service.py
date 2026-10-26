"""Customer ticket reads and atomic ticket creation."""

from __future__ import annotations

import re
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.db.models.models import Message, Ticket
from app.db.repositories import order_repository, ticket_repository
from app.domain.clock import Clock
from app.domain.enums import ComplaintCategory, MessageSenderRole
from app.domain.state_machines import initial_ticket_status
from app.services.ownership import NotFoundError, order_for_customer, ticket_for_customer

DISPLAY_ID_ATTEMPTS = 5
TICKET_DISPLAY_ID_CONSTRAINT = "uq_tickets_display_id"


def list_tickets(
    session: Session,
    customer_id: UUID,
    limit: int,
    offset: int,
    status: str | None,
) -> tuple[list[tuple[Ticket, str]], int]:
    tickets, total = ticket_repository.list_for_customer(
        session, customer_id, limit, offset, status
    )
    rows: list[tuple[Ticket, str]] = []
    for ticket in tickets:
        order = order_repository.get_for_ticket_and_customer(
            session, ticket.order_id, customer_id
        )
        if order is None:
            raise NotFoundError
        rows.append((ticket, order.display_id))
    return rows, total


def get_ticket(
    session: Session, customer_id: UUID, display_id: str
) -> tuple[Ticket, str, dict[str, int]]:
    ticket = ticket_for_customer(session, customer_id, display_id)
    order = order_repository.get_for_ticket_and_customer(session, ticket.order_id, customer_id)
    if order is None:
        raise NotFoundError
    evidence_counts = ticket_repository.evidence_counts_for_ticket(session, ticket.id)
    return ticket, order.display_id, evidence_counts


def create_ticket(
    session: Session,
    customer_id: UUID,
    category: ComplaintCategory,
    order_display_id: str,
    message_text: str,
    clock: Clock,
) -> tuple[Ticket, str]:
    order = order_for_customer(session, customer_id, order_display_id)
    # I allow any complaint category for an owned order; the eligibility engine handles facts later.
    order_id = order.id
    order_id_display = order.display_id
    now = clock.now_utc()
    summary = _summary(message_text)

    # Auth and ownership reads may already have opened a transaction; each attempt starts clean.
    session.rollback()
    for _attempt in range(DISPLAY_ID_ATTEMPTS):
        try:
            with session.begin():
                next_number = ticket_repository.highest_numeric_display_id(session) + 1
                ticket = Ticket(
                    display_id=f"TKT-{next_number}",
                    customer_id=customer_id,
                    order_id=order_id,
                    category=category.value,
                    status=initial_ticket_status().value,
                    summary=summary,
                    created_at=now,
                    updated_at=now,
                )
                session.add(ticket)
                session.flush()
                _save_first_message(session, ticket.id, message_text, now)
                session.flush()
            return ticket, order_id_display
        except IntegrityError as error:
            session.rollback()
            if _constraint_name(error) != TICKET_DISPLAY_ID_CONSTRAINT:
                raise
    raise ApiError(
        503,
        "TICKET_CREATION_UNAVAILABLE",
        "Ticket creation is temporarily unavailable.",
    )


def _save_first_message(
    session: Session, ticket_id: UUID, message_text: str, created_at: datetime
) -> None:
    session.add(
        Message(
            ticket_id=ticket_id,
            sender_role=MessageSenderRole.CUSTOMER.value,
            body=message_text,
            created_at=created_at,
        )
    )


def _summary(message_text: str) -> str:
    collapsed = re.sub(r"\s+", " ", message_text.strip())
    return collapsed[:160]


def _constraint_name(error: IntegrityError) -> str | None:
    original = error.orig
    diagnostic = getattr(original, "diag", None)
    return cast(str | None, getattr(diagnostic, "constraint_name", None))
