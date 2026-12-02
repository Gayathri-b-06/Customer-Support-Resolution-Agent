"""Reviewer queue projections, details and internal notes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import cast
from uuid import UUID, uuid5

from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.db.models.models import (
    Message,
    TicketEvidence,
    TicketNote,
    WorkflowRun,
)
from app.db.repositories import approval_repository, message_repository, reviewer_repository
from app.domain.clock import Clock
from app.domain.enums import NoteKind, ReasonCode, ReviewerNoteKind, TicketStatus
from app.schemas.message_body import normalize_customer_message
from app.services.ownership import MAX_DISPLAY_ID_LENGTH, NotFoundError


class ReviewerServiceError(RuntimeError):
    """Base class for safe reviewer-only operation failures."""


class ReviewerTicketConflictError(ReviewerServiceError):
    """A requested handled marker does not match the ticket's current state."""


class ReviewerNoteInvalidError(ReviewerServiceError):
    """A reviewer note body is blank or outside the supported message rules."""


REFUND_CONFIRMED_ESCALATION_NOTE = "refund confirmed by the payment service; mark handled"


@dataclass(frozen=True)
class QueueEntry:
    item_type: str
    id: str
    ticket_id: str
    category: str
    ticket_status: str
    summary: str | None
    order_id: str
    created_at: datetime
    amount_minor: int | None
    currency: str | None
    approval_status: str | None
    refund_status: str | None
    expires_at: datetime | None
    expired_before: bool
    reason_code: ReasonCode | None


@dataclass(frozen=True)
class ReviewerNote:
    id: UUID
    kind: ReviewerNoteKind
    body: str
    created_at: datetime


@dataclass(frozen=True)
class ReviewEvidence:
    id: UUID
    kind: str
    original_name: str
    content_type: str
    size_bytes: int
    created_at: datetime


@dataclass(frozen=True)
class ReviewMessage:
    sender_role: str
    body: str
    card_type: str | None
    card_payload: dict[str, object] | None
    created_at: datetime


@dataclass(frozen=True)
class ReturnFacts:
    status: str
    inspection_status: str


@dataclass(frozen=True)
class ApprovalDetail:
    approval_id: UUID
    ticket_id: str
    customer_name: str
    category: str
    ticket_status: str
    order_id: str
    order_status: str
    shipment_status: str
    order_verified: bool
    amount_minor: int
    currency: str
    action_type: str
    reason: str
    evidence_refs: tuple[str, ...]
    policy_refs: tuple[str, ...]
    missing_information: tuple[str, ...]
    policy_version: str
    returns: tuple[ReturnFacts, ...]
    approval_status: str
    expires_at: datetime
    decided_by_name: str | None
    decided_at: datetime | None
    refund_status: str | None
    expired_before: bool
    reason_code: ReasonCode | None
    evidence: tuple[ReviewEvidence, ...]
    messages: tuple[ReviewMessage, ...]
    notes: tuple[ReviewerNote, ...]


@dataclass(frozen=True)
class EscalationDetail:
    ticket_id: str
    customer_name: str
    category: str
    ticket_status: str
    summary: str | None
    order_id: str
    reason_code: ReasonCode | None
    evidence: tuple[ReviewEvidence, ...]
    messages: tuple[ReviewMessage, ...]
    notes: tuple[ReviewerNote, ...]


def list_review_queue(
    session: Session, tab: str, limit: int, offset: int
) -> tuple[tuple[QueueEntry, ...], int]:
    rows, total = reviewer_repository.queue_page(session, tab, limit, offset)
    entries = tuple(_queue_entry(row) for row in rows)
    return entries, total


def get_approval_detail(session: Session, approval_id: UUID) -> ApprovalDetail:
    row = reviewer_repository.approval_detail(session, approval_id)
    if row is None:
        raise NotFoundError
    approval, proposal, _run, ticket, order, customer, reviewer = row
    payload = proposal.payload
    evidence_refs = _string_tuple(payload.get("evidence_refs"))
    policy_refs = _string_tuple(payload.get("policy_refs"))
    missing_information = _string_tuple(payload.get("missing_information"))
    returns = reviewer_repository.returns_for_order(session, order.id)
    operation = reviewer_repository.refund_for_proposal(session, proposal.id)
    reason_code = _reason_code_for_ticket(ticket.status, _reason_code_from_run(_run))
    return ApprovalDetail(
        approval_id=approval.id,
        ticket_id=ticket.display_id,
        customer_name=customer.name,
        category=ticket.category,
        ticket_status=ticket.status,
        order_id=order.display_id,
        order_status=order.status,
        shipment_status=order.shipment_status,
        order_verified=ticket.order_id == order.id,
        amount_minor=proposal.amount_minor,
        currency=proposal.currency,
        action_type=proposal.action_type,
        reason=_string(payload.get("reason")),
        evidence_refs=evidence_refs,
        policy_refs=policy_refs,
        missing_information=missing_information,
        policy_version=_string(payload.get("policy_version")),
        returns=tuple(ReturnFacts(item.status, item.inspection_status) for item in returns),
        approval_status=approval.status,
        expires_at=approval.expires_at,
        decided_by_name=reviewer.display_name if reviewer is not None else None,
        decided_at=approval.decided_at,
        refund_status=operation.status if operation is not None else None,
        expired_before=approval_repository.has_expired_approval_for_ticket(session, ticket.id),
        reason_code=reason_code,
        evidence=tuple(
            _evidence(item) for item in reviewer_repository.evidence_for_ticket(session, ticket.id)
        ),
        messages=tuple(
            _message(item) for item in message_repository.all_for_ticket(session, ticket.id)
        ),
        notes=tuple(
            _note(item) for item in reviewer_repository.notes_for_ticket(session, ticket.id)
        ),
    )


def get_escalation_detail(session: Session, ticket_display_id: str) -> EscalationDetail:
    if len(ticket_display_id) > MAX_DISPLAY_ID_LENGTH:
        raise NotFoundError
    row = reviewer_repository.escalation_detail(session, ticket_display_id)
    if row is None:
        raise NotFoundError
    ticket, order, run, customer = row
    return EscalationDetail(
        ticket_id=ticket.display_id,
        customer_name=customer.name,
        category=ticket.category,
        ticket_status=ticket.status,
        summary=ticket.summary,
        order_id=order.display_id,
        reason_code=_reason_code_from_run(run),
        evidence=tuple(
            _evidence(item) for item in reviewer_repository.evidence_for_ticket(session, ticket.id)
        ),
        messages=tuple(
            _message(item) for item in message_repository.all_for_ticket(session, ticket.id)
        ),
        notes=tuple(
            _note(item) for item in reviewer_repository.notes_for_ticket(session, ticket.id)
        ),
    )


def add_reviewer_note(
    session: Session,
    ticket_display_id: str,
    reviewer_id: UUID,
    kind: NoteKind,
    body: str,
    clock: Clock,
) -> ReviewerNote:
    if len(ticket_display_id) > MAX_DISPLAY_ID_LENGTH:
        raise NotFoundError
    try:
        normalized_body = normalize_customer_message(body)
    except ValueError as error:
        raise ReviewerNoteInvalidError("note body is invalid") from error
    now = clock.now_utc()
    if now.tzinfo is None:
        raise ReviewerNoteInvalidError("reviewer note clock is invalid")

    session.rollback()
    with session.begin():
        ticket = reviewer_repository.lock_ticket_by_display_id(session, ticket_display_id)
        if ticket is None:
            raise NotFoundError
        if kind is NoteKind.HANDLED_MANUALLY:
            if ticket.status != TicketStatus.ESCALATED.value:
                raise ReviewerTicketConflictError("only escalated tickets can be marked handled")
            existing = reviewer_repository.handled_note_for_ticket(session, ticket.id)
            if existing is not None:
                return _note(existing)
        note = TicketNote(
            ticket_id=ticket.id,
            author_id=reviewer_id,
            kind=kind.value,
            body=normalized_body,
            created_at=now,
        )
        session.add(note)
        session.flush()
        return _note(note)


def add_refund_confirmation_note_in_transaction(
    session: Session,
    ticket_id: UUID,
    operation_id: UUID,
    reviewer_id: UUID,
    created_at: datetime,
) -> ReviewerNote:
    """Add the reviewer-only note once, keyed by the succeeded operation."""
    if not session.in_transaction():
        raise RuntimeError("refund confirmation notes require an open transaction")
    note_id = uuid5(operation_id, "refund-confirmation-escalation-note")
    row = reviewer_repository.insert_operation_note(
        session,
        note_id=note_id,
        ticket_id=ticket_id,
        author_id=reviewer_id,
        kind=ReviewerNoteKind.SYSTEM_REFUND_CONFIRMED.value,
        body=REFUND_CONFIRMED_ESCALATION_NOTE,
        created_at=created_at,
    )
    if (
        row.ticket_id != ticket_id
        or row.author_id != reviewer_id
        or row.kind != ReviewerNoteKind.SYSTEM_REFUND_CONFIRMED.value
        or row.body != REFUND_CONFIRMED_ESCALATION_NOTE
    ):
        raise ReviewerNoteInvalidError("refund confirmation note key was used for other content")
    return _note(row)


def _queue_entry(row: RowMapping) -> QueueEntry:
    amount = row["amount_minor"]
    return QueueEntry(
        item_type=cast(str, row["item_type"]),
        id=cast(str, row["id"]),
        ticket_id=cast(str, row["ticket_id"]),
        category=cast(str, row["category"]),
        ticket_status=cast(str, row["ticket_status"]),
        summary=cast(str | None, row["summary"]),
        order_id=cast(str, row["order_id"]),
        created_at=cast(datetime, row["created_at"]),
        amount_minor=cast(int | None, amount),
        currency=cast(str | None, row["currency"]),
        approval_status=cast(str | None, row["approval_status"]),
        refund_status=cast(str | None, row["refund_status"]),
        expires_at=cast(datetime | None, row["expires_at"]),
        expired_before=bool(row["expired_before"]),
        reason_code=_parse_reason_code(row["reason_code"]),
    )


def _reason_code_for_ticket(ticket_status: str, run_reason: ReasonCode | None) -> ReasonCode | None:
    return run_reason if ticket_status == TicketStatus.ESCALATED.value else None


def _reason_code_from_run(run: WorkflowRun) -> ReasonCode | None:
    metrics = run.metrics
    if not isinstance(metrics, dict):
        return None
    return _parse_reason_code(metrics.get("reason_code"))


def _parse_reason_code(value: object) -> ReasonCode | None:
    if not isinstance(value, str):
        return None
    try:
        return ReasonCode(value)
    except ValueError:
        return None


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _string(value: object) -> str:
    return value if isinstance(value, str) else ""


def _evidence(row: TicketEvidence) -> ReviewEvidence:
    return ReviewEvidence(
        row.id, row.kind, row.original_name, row.content_type, row.size_bytes, row.created_at
    )


def _message(row: Message) -> ReviewMessage:
    return ReviewMessage(row.sender_role, row.body, row.card_type, row.card_payload, row.created_at)


def _note(row: TicketNote) -> ReviewerNote:
    return ReviewerNote(row.id, ReviewerNoteKind(row.kind), row.body, row.created_at)
