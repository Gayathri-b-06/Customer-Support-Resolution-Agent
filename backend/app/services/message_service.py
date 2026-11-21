"""Customer and internal message persistence for ticket conversations."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.models import Message
from app.db.repositories import message_repository
from app.domain.clock import Clock
from app.domain.enums import MessageSenderRole, RefundOperationStatus, TicketStatus
from app.domain.status_messages import customer_status_message
from app.schemas.chat_cards import validate_card_payload
from app.schemas.message_body import normalize_customer_message
from app.schemas.messages import InternalMessageSender
from app.services.chat_card_service import BuiltChatCard
from app.services.ownership import NotFoundError, ticket_for_customer

EVIDENCE_UPLOAD_SYSTEM_MESSAGE = "Photo evidence uploaded."


class WorkflowCardConflictError(ValueError):
    """A workflow tried to reuse a card key for different customer-visible content."""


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
    normalized_card_type, normalized_payload = _validated_card(card_type, card_payload)
    session.rollback()
    return _save_message_and_advance_ticket(
        session,
        ticket_id=ticket_id,
        customer_id=None,
        sender_role=MessageSenderRole(sender_role),
        body=normalized_body,
        created_at=clock.now_utc(),
        card_type=normalized_card_type,
        card_payload=normalized_payload,
    )


def add_agent_card_message(
    session: Session,
    ticket_id: UUID,
    card: BuiltChatCard,
    workflow_key: str,
    clock: Clock,
) -> Message:
    """Persist a validated workflow card once, always as an agent message."""
    if not workflow_key or len(workflow_key) > 200:
        raise ValueError("workflow card key is invalid")
    body = normalize_customer_message(card.body)
    payload = validate_card_payload(card.card_type, card.payload)
    session.rollback()
    with session.begin():
        message, inserted = message_repository.insert_workflow_card_message(
            session,
            ticket_id=ticket_id,
            body=body,
            card_type=card.card_type,
            card_payload=payload,
            workflow_key=workflow_key,
            created_at=clock.now_utc(),
        )
        if not inserted:
            if (
                message.ticket_id != ticket_id
                or message.sender_role != MessageSenderRole.AGENT.value
                or message.body != body
                or message.card_type != card.card_type
                or message.card_payload != payload
            ):
                raise WorkflowCardConflictError(
                    "workflow card key was already used for different content"
                )
            return message
        if not message_repository.advance_ticket_updated_at(
            session, ticket_id, message.created_at
        ):
            raise NotFoundError
    return message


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


def add_refund_confirmation_message_in_transaction(
    session: Session,
    ticket_id: UUID,
    operation_id: UUID,
    amount_minor: int,
    created_at: datetime,
) -> Message:
    """Save the fixed success message once, in the ticket-update transaction."""
    if not session.in_transaction():
        raise RuntimeError("refund confirmation messages require an open transaction")
    workflow_key = f"refund-confirmed:{operation_id}"
    body = customer_status_message(
        TicketStatus.RESOLVED,
        RefundOperationStatus.SUCCEEDED,
        amount_paise=amount_minor,
    )
    message, _inserted = message_repository.insert_workflow_system_message(
        session,
        ticket_id=ticket_id,
        body=body,
        workflow_key=workflow_key,
        created_at=created_at,
    )
    if (
        message.ticket_id != ticket_id
        or message.sender_role != MessageSenderRole.SYSTEM.value
        or message.body != body
        or message.card_type is not None
        or message.card_payload is not None
    ):
        raise WorkflowCardConflictError("refund confirmation key was used for other content")
    if not message_repository.advance_ticket_updated_at(session, ticket_id, created_at):
        raise NotFoundError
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


def _validated_card(
    card_type: str | None,
    card_payload: dict[str, object] | None,
) -> tuple[str | None, dict[str, object] | None]:
    if card_type is None and card_payload is None:
        return None, None
    if card_type is None or card_payload is None:
        raise ValueError("card type and payload must be supplied together")
    return card_type, validate_card_payload(card_type, card_payload)
