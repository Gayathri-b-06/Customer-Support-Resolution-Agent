"""Customer and internal message persistence for ticket conversations."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.models import Message
from app.db.repositories import message_repository
from app.domain.clock import Clock
from app.domain.enums import MessageSenderRole
from app.schemas.message_body import normalize_customer_message
from app.schemas.messages import InternalMessageSender
from app.services.ownership import NotFoundError, ticket_for_customer

EVIDENCE_UPLOAD_SYSTEM_MESSAGE = "Photo evidence uploaded."


def list_customer_messages(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    limit: int,
    offset: int,
) -> tuple[list[Message], int]:
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    return message_repository.list_for_ticket(session, ticket.id, limit, offset)


def post_customer_message(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    body: str,
    clock: Clock,
) -> Message:
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    ticket_id = ticket.id
    created_at = clock.now_utc()
    normalized_body = normalize_customer_message(body)

    # The ownership read opened a transaction; I start writes in a clean transaction.
    session.rollback()
    return _save_message_and_advance_ticket(
        session,
        ticket_id=ticket_id,
        customer_id=customer_id,
        sender_role=MessageSenderRole.CUSTOMER,
        body=normalized_body,
        created_at=created_at,
        card_type=None,
        card_payload=None,
    )


def add_internal_message(
    session: Session,
    ticket_id: UUID,
    sender_role: InternalMessageSender,
    body: str,
    clock: Clock,
    card_type: str | None = None,
    card_payload: dict[str, object] | None = None,
) -> Message:
    """Save an agent or system message for trusted Phase 2 service callers."""
    normalized_body = normalize_customer_message(body)
    session.rollback()
    return _save_message_and_advance_ticket(
        session,
        ticket_id=ticket_id,
        customer_id=None,
        sender_role=MessageSenderRole(sender_role),
        body=normalized_body,
        created_at=clock.now_utc(),
        card_type=card_type,
        card_payload=card_payload,
    )


def add_evidence_system_message_in_transaction(
    session: Session,
    ticket_id: UUID,
    evidence_id: UUID,
    created_at: datetime,
) -> Message:
    """Add the fixed evidence notice to the caller's existing transaction."""
    if not session.in_transaction():
        raise RuntimeError("evidence system messages require an open transaction")
    message = Message(
        ticket_id=ticket_id,
        sender_role=MessageSenderRole.SYSTEM.value,
        body=EVIDENCE_UPLOAD_SYSTEM_MESSAGE,
        attachment_id=evidence_id,
        created_at=created_at,
    )
    session.add(message)
    session.flush()
    return message


def _save_message_and_advance_ticket(
    session: Session,
    ticket_id: UUID,
    customer_id: UUID | None,
    sender_role: MessageSenderRole,
    body: str,
    created_at: datetime,
    card_type: str | None,
    card_payload: dict[str, object] | None,
) -> Message:
    with session.begin():
        message = Message(
            ticket_id=ticket_id,
            sender_role=sender_role.value,
            body=body,
            card_type=card_type,
            card_payload=card_payload,
            created_at=created_at,
        )
        session.add(message)
        session.flush()
        ticket_updated = message_repository.advance_ticket_updated_at(
            session, ticket_id, created_at, customer_id
        )
        if not ticket_updated:
            raise NotFoundError
    return message
