"""Derive human-assisted or fully automated mode from persisted reviewer actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast
from uuid import UUID

from sqlalchemy import and_, exists, select
from sqlalchemy.orm import Session

from app.db.models.models import (
    ActionProposal,
    Approval,
    AuditEvent,
    Ticket,
    TicketNote,
    User,
    WorkflowRun,
)
from app.domain.enums import TicketStatus
from evals.case_schema import ResolutionMode


class EvalTicketMissingError(LookupError):
    """Raised when the scenario ticket cannot be found in the evaluation database."""


@dataclass(frozen=True)
class ObservedMode:
    mode: ResolutionMode
    is_escalation: bool


def observed_mode_for_ticket(session: Session, ticket_id: UUID) -> ObservedMode:
    """Count only reviewer decisions or reviewer-authored notes for this ticket."""
    approval_action = exists(
        select(Approval.id)
        .join(ActionProposal, ActionProposal.id == Approval.proposal_id)
        .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
        .join(
            AuditEvent,
            and_(
                AuditEvent.run_id == WorkflowRun.id,
                AuditEvent.ticket_id == WorkflowRun.ticket_id,
            ),
        )
        .where(
            WorkflowRun.ticket_id == Ticket.id,
            Approval.reviewer_id.is_not(None),
            Approval.decided_at.is_not(None),
            Approval.decision.in_(("approve", "reject")),
            AuditEvent.event_type == "approval_decided",
            AuditEvent.actor == "reviewer",
        )
    )
    reviewer_note = exists(
        select(TicketNote.id)
        .join(User, User.id == TicketNote.author_id)
        .where(
            TicketNote.ticket_id == Ticket.id,
            TicketNote.kind.in_(("note", "handled_manually")),
            User.role == "reviewer",
        )
    )
    row = session.execute(
        select(Ticket.status, approval_action, reviewer_note).where(Ticket.id == ticket_id)
    ).one_or_none()
    if row is None:
        raise EvalTicketMissingError("evaluation ticket is missing")

    status, has_decision, has_note = cast(tuple[str, bool, bool], row)
    is_escalation = status == TicketStatus.ESCALATED.value
    mode: ResolutionMode = (
        "human_assisted" if has_decision or has_note else "fully_automated"
    )
    return ObservedMode(mode=mode, is_escalation=is_escalation)
