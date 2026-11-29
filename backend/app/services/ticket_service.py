"""Customer ticket reads and atomic ticket creation."""

from __future__ import annotations

import re
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.db.models.models import Message, RefundOperation, Ticket
from app.db.repositories import (
    approval_repository,
    message_repository,
    order_repository,
    ticket_repository,
    workflow_run_repository,
)
from app.domain.clock import Clock
from app.domain.enums import (
    ComplaintCategory,
    MessageSenderRole,
    RefundOperationStatus,
    TicketStatus,
)
from app.domain.state_machines import (
    InvalidStateTransitionError,
    initial_ticket_status,
    transition_ticket_status,
)
from app.domain.status_messages import StatusMessageError, customer_status_message
from app.services.ownership import NotFoundError, order_for_customer, ticket_for_customer

DISPLAY_ID_ATTEMPTS = 5
TICKET_DISPLAY_ID_CONSTRAINT = "uq_tickets_display_id"


class TicketStatusChangeError(RuntimeError):
    """Base class for typed, internal ticket status failures."""

    code = "TICKET_STATUS_CHANGE_FAILED"


class TicketForStatusChangeNotFoundError(TicketStatusChangeError):
    code = "TICKET_NOT_FOUND"


class StaleTicketStatusError(TicketStatusChangeError):
    code = "STALE_TICKET_STATUS"


class InvalidTicketStatusTransitionError(TicketStatusChangeError):
    code = "INVALID_TICKET_STATUS_TRANSITION"


class TicketStatusGuardError(TicketStatusChangeError):
    code = "TICKET_STATUS_GUARD_FAILED"


_REFUND_STATUS_GUARDED = frozenset(
    {
        TicketStatus.PROCESSING,
        TicketStatus.BEING_CHECKED,
        TicketStatus.RESOLVED,
        TicketStatus.FAILED,
    }
)
_ORDER_STATUS_ALLOWED = frozenset(
    {
        TicketStatus.RECEIVED,
        TicketStatus.INVESTIGATING,
        TicketStatus.NEEDS_INFORMATION,
        TicketStatus.ESCALATED,
        TicketStatus.RESOLVED,
    }
)
_REFUND_ACTIVE_EXCLUDED = frozenset(
    {RefundOperationStatus.FAILED.value, RefundOperationStatus.CANCELLED.value}
)


def list_tickets(
    session: Session,
    customer_id: UUID,
    limit: int,
    offset: int,
    statuses: tuple[str, ...] | None,
) -> tuple[list[tuple[Ticket, str]], int]:
    tickets, total = ticket_repository.list_for_customer(
        session, customer_id, limit, offset, statuses
    )
    rows: list[tuple[Ticket, str]] = []
    for ticket in tickets:
        order = order_repository.get_for_ticket_and_customer(session, ticket.order_id, customer_id)
        if order is None:
            raise NotFoundError
        rows.append((ticket, order.display_id))
    return rows, total


def get_ticket(
    session: Session, customer_id: UUID, display_id: str
) -> tuple[Ticket, str, dict[str, int], UUID | None]:
    ticket = ticket_for_customer(session, customer_id, display_id)
    order = order_repository.get_for_ticket_and_customer(session, ticket.order_id, customer_id)
    if order is None:
        raise NotFoundError
    evidence_counts = ticket_repository.evidence_counts_for_ticket(session, ticket.id)
    latest_run = workflow_run_repository.latest_for_ticket(session, ticket.id)
    return ticket, order.display_id, evidence_counts, latest_run.id if latest_run else None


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


def change_ticket_status(
    session: Session,
    ticket_id: UUID,
    expected_current_status: TicketStatus,
    new_status: TicketStatus,
    now: datetime,
    *,
    verified_answer_delivered: bool = False,
) -> Ticket:
    """Apply one verified status change inside the caller's transaction."""
    ticket = ticket_repository.lock_ticket_for_status_change(session, ticket_id)
    if ticket is None:
        raise TicketForStatusChangeNotFoundError("ticket is not available for status change")

    try:
        current_status = TicketStatus(ticket.status)
    except ValueError as error:
        raise InvalidTicketStatusTransitionError("stored ticket status is invalid") from error
    if current_status is not expected_current_status:
        raise StaleTicketStatusError("ticket status changed before this update")

    try:
        transition_ticket_status(current_status, new_status)
    except InvalidStateTransitionError as error:
        raise InvalidTicketStatusTransitionError(
            "ticket status transition is not allowed"
        ) from error

    if ticket.category == ComplaintCategory.ORDER_STATUS.value:
        if new_status not in _ORDER_STATUS_ALLOWED:
            raise TicketStatusGuardError("order-status tickets cannot use this status")
        if new_status is TicketStatus.RESOLVED and not verified_answer_delivered:
            raise TicketStatusGuardError("verified order status answer is required")
    elif new_status in _REFUND_STATUS_GUARDED:
        _require_refund_operation_for_status(session, ticket, new_status)

    ticket.status = new_status.value
    # I keep timestamps moving forward even if a retry arrives with an older clock value.
    ticket.updated_at = cast(datetime, func.greatest(Ticket.updated_at, now))
    session.flush()
    session.refresh(ticket, attribute_names=["updated_at"])
    return ticket


def ticket_status_text(
    status_value: TicketStatus,
    *,
    refund_status: RefundOperationStatus | None = None,
    amount_paise: int | None = None,
    detail: str | None = None,
    approval_expired: bool = False,
) -> str:
    """Return the existing fixed customer wording through the service boundary."""
    return customer_status_message(
        status_value,
        refund_status=refund_status,
        amount_paise=amount_paise,
        detail=detail,
        approval_expired=approval_expired,
    )


def status_text_for_ticket(session: Session, ticket: Ticket) -> str | None:
    """Use the saved verified order card for a resolved order-status ticket."""
    status = TicketStatus(ticket.status)
    if status is TicketStatus.NOT_APPROVED:
        reason = approval_repository.latest_rejection_reason_for_ticket(session, ticket.id)
        return ticket_status_text(status, detail=reason)
    if status is TicketStatus.AWAITING_REVIEW:
        expired = approval_repository.has_expired_approval_for_ticket(session, ticket.id)
        return ticket_status_text(status, approval_expired=expired)
    if ticket.category == ComplaintCategory.ORDER_STATUS.value and status is TicketStatus.RESOLVED:
        for message in reversed(message_repository.all_for_ticket(session, ticket.id)):
            if (
                message.sender_role == MessageSenderRole.AGENT.value
                and message.card_type == "order_card"
                and isinstance(message.card_payload, dict)
                and isinstance(message.card_payload.get("status_text"), str)
            ):
                return cast(str, message.card_payload["status_text"])
        return None
    if status in {
        TicketStatus.PROCESSING,
        TicketStatus.BEING_CHECKED,
        TicketStatus.RESOLVED,
        TicketStatus.FAILED,
    }:
        returns = ticket_repository.list_returns_for_order(session, ticket.order_id)
        if len(returns) != 1:
            return None
        operations = ticket_repository.list_refund_operations_for_return(
            session, ticket.order_id, returns[0].id
        )
        active = tuple(row for row in operations if row.status not in _REFUND_ACTIVE_EXCLUDED)
        selected: RefundOperation | None = None
        if status is TicketStatus.FAILED and operations:
            latest_time = max(row.created_at for row in operations)
            latest = tuple(row for row in operations if row.created_at == latest_time)
            if len(latest) == 1:
                selected = latest[0]
        elif len(active) == 1:
            selected = active[0]
        if selected is None:
            return None
        try:
            return ticket_status_text(
                status,
                refund_status=RefundOperationStatus(selected.status),
                amount_paise=selected.amount_minor,
            )
        except (StatusMessageError, ValueError):
            return None
    try:
        return ticket_status_text(status)
    except StatusMessageError:
        return None


def _require_refund_operation_for_status(
    session: Session, ticket: Ticket, new_status: TicketStatus
) -> None:
    returns = ticket_repository.list_returns_for_order(session, ticket.order_id)
    if len(returns) != 1:
        raise TicketStatusGuardError("ticket order must have exactly one return")
    operations = ticket_repository.list_refund_operations_for_return(
        session, ticket.order_id, returns[0].id
    )

    if new_status is TicketStatus.FAILED:
        _require_latest_failed_operation(operations)
        return

    active = tuple(
        operation for operation in operations if operation.status not in _REFUND_ACTIVE_EXCLUDED
    )
    if len(active) != 1:
        raise TicketStatusGuardError("ticket needs exactly one active refund operation")

    allowed_statuses = {
        TicketStatus.PROCESSING: {
            RefundOperationStatus.RESERVED.value,
            RefundOperationStatus.SUBMITTED.value,
            RefundOperationStatus.PROCESSING.value,
        },
        TicketStatus.BEING_CHECKED: {
            RefundOperationStatus.UNKNOWN.value,
            RefundOperationStatus.PENDING_RECONCILIATION.value,
        },
        TicketStatus.RESOLVED: {RefundOperationStatus.SUCCEEDED.value},
    }
    if active[0].status not in allowed_statuses[new_status]:
        raise TicketStatusGuardError("refund operation does not verify the requested status")


def _require_latest_failed_operation(operations: tuple[RefundOperation, ...]) -> None:
    active = tuple(
        operation for operation in operations if operation.status not in _REFUND_ACTIVE_EXCLUDED
    )
    if active or not operations:
        raise TicketStatusGuardError("failed ticket needs no active refund operation")

    latest_time = max(operation.created_at for operation in operations)
    latest = tuple(operation for operation in operations if operation.created_at == latest_time)
    if len(latest) != 1 or latest[0].status != RefundOperationStatus.FAILED.value:
        raise TicketStatusGuardError("latest refund operation does not verify failure")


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
