"""Append redacted audit events and build safe, code-labelled timelines."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import (
    ActionProposal,
    AuditEvent,
    Order,
    RefundOperation,
    Ticket,
    WorkflowRun,
)
from app.db.repositories import approval_repository, audit_repository

MAX_AUDIT_PAYLOAD_FIELDS: Final = 12
EVENT_LABELS: Final[dict[str, str]] = {
    "classification_completed": "Request classified",
    "tool_completed": "Verified information checked",
    "rules_completed": "Eligibility checked",
    "proposal_saved": "Refund proposal sent for review",
    "approval_decided": "Reviewer decision recorded",
    "refund_provider_result": "Payment service updated",
    "provider_record_mismatch": "Payment details need review",
    "provider_rejected": "Payment service declined the refund",
    "provider_record_reconciled": "Payment status confirmed",
    "provider_outcome_unknown": "Payment status is being checked",
    "reconciliation_escalated": "Case sent for review",
    "workflow_checkpoint_state_invalid": "Workflow state could not be restored",
}
GENERIC_EVENT_LABEL = "Activity recorded"
ALLOWED_PAYLOAD_FIELDS: Final[dict[str, frozenset[str]]] = {
    "classification_completed": frozenset(
        {"category", "confidence", "mismatch", "mixed_issue", "prompt_version"}
    ),
    "tool_completed": frozenset({"tool", "success"}),
    "rules_completed": frozenset({"outcome", "reason_code"}),
    "proposal_saved": frozenset({"status"}),
    "approval_decided": frozenset({"decision", "status"}),
    "refund_provider_result": frozenset({"status"}),
    "provider_record_mismatch": frozenset({"status"}),
    "provider_rejected": frozenset({"status"}),
    "provider_record_reconciled": frozenset({"status"}),
    "provider_outcome_unknown": frozenset({"status"}),
    "reconciliation_escalated": frozenset({"status"}),
    "workflow_checkpoint_state_invalid": frozenset({"reason_code"}),
}


@dataclass(frozen=True)
class AuditLockRecord:
    order: Order | None
    ticket: Ticket | None
    run: WorkflowRun
    proposal: ActionProposal | None
    refund_operation: RefundOperation | None


@dataclass(frozen=True)
class AuditTimelineItem:
    id: UUID
    label: str
    created_at: datetime
    payload: dict[str, object]


def lock_run_context(session: Session, run_id: UUID) -> AuditLockRecord | None:
    """Lock related rows in Order, Ticket, Run, Proposal, RefundOperation order."""
    run_candidate = session.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id))
    if run_candidate is None:
        return None
    ticket_candidate = session.scalar(
        select(Ticket).where(Ticket.id == run_candidate.ticket_id)
    )
    if ticket_candidate is None:
        run = approval_repository.get_run(session, run_id, for_update=True)
        return AuditLockRecord(None, None, run, None, None) if run is not None else None
    order = approval_repository.get_order(session, ticket_candidate.order_id, for_update=True)
    ticket = approval_repository.get_ticket(session, ticket_candidate.id, for_update=True)
    run = approval_repository.get_run(session, run_id, for_update=True)
    proposal_candidate = session.scalar(
        select(ActionProposal).where(ActionProposal.run_id == run_id).order_by(ActionProposal.id)
    )
    proposal = (
        approval_repository.get_proposal(session, proposal_candidate.id, for_update=True)
        if proposal_candidate is not None
        else None
    )
    operation_candidate = (
        session.scalar(
            select(RefundOperation)
            .where(RefundOperation.proposal_id == proposal.id)
            .order_by(RefundOperation.created_at, RefundOperation.id)
        )
        if proposal is not None
        else None
    )
    operation = (
        session.scalar(
            select(RefundOperation)
            .where(RefundOperation.id == operation_candidate.id)
            .with_for_update()
        )
        if operation_candidate is not None
        else None
    )
    if order is None or ticket is None or run is None or ticket.order_id != order.id:
        return None
    if run.ticket_id != ticket.id or (proposal is not None and proposal.run_id != run.id):
        return None
    if operation is not None and proposal is not None and operation.proposal_id != proposal.id:
        return None
    return AuditLockRecord(order, ticket, run, proposal, operation)


def add_event(
    session: Session,
    *,
    run_id: UUID,
    event_type: str,
    actor: str,
    payload: dict[str, object],
    created_at: datetime,
    ticket_id: UUID | None = None,
    lock_context: bool = True,
) -> AuditEvent:
    """Add only allowlisted payload data inside the caller's transaction."""
    if lock_context:
        context = lock_run_context(session, run_id)
        if context is None:
            raise ValueError("audit run context is unavailable")
        if ticket_id is not None and context.ticket is not None and ticket_id != context.ticket.id:
            raise ValueError("audit ticket does not belong to the run")
        ticket_id = context.ticket.id if context.ticket is not None else None
    allowed_fields = ALLOWED_PAYLOAD_FIELDS.get(event_type, frozenset())
    redacted_payload = {
        key: value
        for key, value in payload.items()
        if key in allowed_fields and _safe_scalar(value)
    }
    if len(redacted_payload) > MAX_AUDIT_PAYLOAD_FIELDS:
        raise ValueError("audit payload exceeds its field limit")
    event = AuditEvent(
        run_id=run_id,
        ticket_id=ticket_id,
        actor=actor,
        event_type=event_type,
        redacted_payload=redacted_payload,
        created_at=created_at,
    )
    session.add(event)
    session.flush()
    return event


def timeline_for_run(
    session: Session, run_id: UUID, limit: int, offset: int, *, customer_id: UUID | None
) -> tuple[tuple[AuditTimelineItem, ...], int]:
    total = audit_repository.count_for_run(session, run_id, customer_id=customer_id)
    events = audit_repository.page_for_run(
        session, run_id, limit, offset, customer_id=customer_id
    )
    return (
        tuple(
            AuditTimelineItem(
                id=event.id,
                label=EVENT_LABELS.get(event.event_type, GENERIC_EVENT_LABEL),
                created_at=event.created_at,
                payload=_redact_existing_payload(event.event_type, event.redacted_payload),
            )
            for event in events
        ),
        total,
    )


def run_is_owned_by_customer(session: Session, run_id: UUID, customer_id: UUID) -> bool:
    return audit_repository.customer_run_exists(session, run_id, customer_id)


def _safe_scalar(value: object) -> bool:
    return value is None or isinstance(value, (str, bool, int, float))


def _redact_existing_payload(
    event_type: str, payload: dict[str, object] | None
) -> dict[str, object]:
    if payload is None:
        return {}
    allowed_fields = ALLOWED_PAYLOAD_FIELDS.get(event_type)
    if allowed_fields is None:
        return {}
    return {
        key: value
        for key, value in payload.items()
        if key in allowed_fields and _safe_scalar(value)
    }
