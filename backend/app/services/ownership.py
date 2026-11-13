"""Shared ownership checks for customer-facing data access."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.models import Customer, Message, Order, Ticket, TicketEvidence
from app.db.repositories import customer_repository, ownership_repository

MAX_DISPLAY_ID_LENGTH = 64
MAX_UUID_TEXT_LENGTH = 36


class NotFoundError(Exception):
    """A record is missing or is not owned by the signed-in customer."""


class CustomerProfileMissingError(Exception):
    """The authenticated customer user has no customer profile row."""


def customer_for_user(session: Session, user_id: UUID) -> Customer:
    customer = customer_repository.get_by_user_id(session, user_id)
    if customer is None:
        raise CustomerProfileMissingError
    return customer


def order_for_customer(session: Session, customer_id: UUID, display_id: str) -> Order:
    _check_display_id_length(display_id)
    order = ownership_repository.get_order_for_customer(session, display_id, customer_id)
    if order is None:
        raise NotFoundError
    return order


def order_for_customer_context(
    session: Session, customer_id: UUID, order_id: UUID, ticket_id: UUID
) -> Order:
    order = ownership_repository.get_order_for_customer_context(
        session, order_id, ticket_id, customer_id
    )
    if order is None:
        raise NotFoundError
    return order


def ticket_for_customer_context(
    session: Session, customer_id: UUID, ticket_id: UUID, order_id: UUID
) -> Ticket:
    ticket = ownership_repository.get_ticket_for_customer_context(
        session, ticket_id, order_id, customer_id
    )
    if ticket is None:
        raise NotFoundError
    return ticket


def ticket_for_customer(session: Session, customer_id: UUID, display_id: str) -> Ticket:
    _check_display_id_length(display_id)
    ticket = ownership_repository.get_ticket_for_customer(session, display_id, customer_id)
    if ticket is None:
        raise NotFoundError
    return ticket


def order_for_customer_ticket(
    session: Session, customer_id: UUID, ticket_display_id: str
) -> Order:
    _check_display_id_length(ticket_display_id)
    order = ownership_repository.get_order_for_customer_ticket(
        session, ticket_display_id, customer_id
    )
    if order is None:
        raise NotFoundError
    return order


def evidence_for_customer_ticket(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    evidence_id: str,
) -> TicketEvidence:
    _check_display_id_length(ticket_display_id)
    parsed_evidence_id = _parse_evidence_id(evidence_id)
    evidence = ownership_repository.get_evidence_for_customer_ticket(
        session, ticket_display_id, customer_id, parsed_evidence_id
    )
    if evidence is None:
        raise NotFoundError
    return evidence


def messages_for_customer_ticket(
    session: Session, customer_id: UUID, ticket_display_id: str
) -> tuple[Message, ...]:
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    return ownership_repository.list_messages_for_ticket(session, ticket.id)


def _check_display_id_length(display_id: str) -> None:
    if len(display_id) > MAX_DISPLAY_ID_LENGTH:
        raise NotFoundError


def _parse_evidence_id(evidence_id: str) -> UUID:
    if len(evidence_id) > MAX_UUID_TEXT_LENGTH:
        raise NotFoundError
    try:
        return UUID(evidence_id)
    except ValueError as error:
        raise NotFoundError from error
