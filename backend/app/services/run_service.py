"""Ownership-checked workflow run records and status transitions."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.models import Ticket, WorkflowRun
from app.db.repositories import customer_repository
from app.db.repositories import workflow_run_repository as repository
from app.domain.clock import Clock, business_date_from_utc
from app.domain.enums import ComplaintCategory, RunStatus, TicketStatus
from app.domain.state_machines import transition_run_status
from app.services.ownership import NotFoundError, order_for_customer_context, ticket_for_customer
from app.services.ticket_service import change_ticket_status
from app.workflows.state import WorkflowState


class RunStatusView:
    """Public, owner-scoped run fields without database model leakage."""

    def __init__(self, run: WorkflowRun, ticket: Ticket) -> None:
        self.run_id = run.id
        self.status = RunStatus(run.status)
        self.ticket_display_id = ticket.display_id
        self.ticket_status = TicketStatus(ticket.status)
        self.metrics = dict(run.metrics or {})


def owned_ticket_context(
    session: Session,
    customer_id: UUID,
    authenticated_user_id: UUID,
    ticket_display_id: str,
    run_id: UUID,
) -> tuple[Ticket, WorkflowState]:
    """Build immutable workflow identity and policy context from owned records."""
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    order = order_for_customer_context(session, customer_id, ticket.order_id, ticket.id)
    return ticket, {
        "run_id": str(run_id),
        "authenticated_user_id": str(authenticated_user_id),
        "customer_id": str(customer_id),
        "ticket_id": str(ticket.id),
        "order_id": str(order.id),
        "policy_date": business_date_from_utc(order.purchased_at).isoformat(),
        "complaint_category": ComplaintCategory(ticket.category),
        "step_count": 0,
        "model_call_count": 0,
    }


def run_status_for_customer(session: Session, customer_id: UUID, run_id: UUID) -> RunStatusView:
    """Return a run only when its ticket belongs to the signed-in customer."""
    owned = repository.get_for_customer(session, run_id, customer_id)
    if owned is None:
        raise NotFoundError
    run, ticket = owned
    return RunStatusView(run, ticket)


def lock_run_for_customer(
    session: Session, customer_id: UUID, run_id: UUID
) -> tuple[WorkflowRun, Ticket] | None:
    return repository.get_for_customer(session, run_id, customer_id, for_update=True)


def waiting_run_for_ticket(
    session: Session, customer_id: UUID, ticket_display_id: str
) -> WorkflowRun | None:
    # The display id and customer id are filtered in the same database query.
    return repository.waiting_for_customer_ticket(session, customer_id, ticket_display_id)


def create_or_get_active_run(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    run_id: UUID,
    now: datetime,
) -> tuple[WorkflowRun, Ticket, bool]:
    """Create one run under the ticket lock and move a new ticket to investigating."""
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    order_for_customer_context(session, customer_id, ticket.order_id, ticket.id)
    session.rollback()
    with session.begin():
        locked_ticket = repository.lock_ticket_for_run(session, ticket.id, customer_id)
        if locked_ticket is None:
            raise NotFoundError
        active = repository.active_for_ticket(session, locked_ticket.id)
        if active is not None:
            return active, locked_ticket, False
        run = repository.create_run(session, locked_ticket.id, run_id)
        run.started_at = now
        transition_run(session, run, RunStatus.RUNNING, now)
        if TicketStatus(locked_ticket.status) is TicketStatus.RECEIVED:
            change_ticket_status(
                session,
                locked_ticket.id,
                TicketStatus.RECEIVED,
                TicketStatus.INVESTIGATING,
                now,
            )
        return run, locked_ticket, True


def run_by_id(session: Session, run_id: UUID, *, lock: bool = False) -> WorkflowRun | None:
    return repository.get_by_id(session, run_id, for_update=lock)


def recoverable_run_ids(session: Session, limit: int) -> tuple[UUID, ...]:
    return repository.recoverable_ids(session, limit)


def run_context_for_recovery(
    session: Session, run: WorkflowRun
) -> tuple[WorkflowState, Ticket] | None:
    ticket = session.get(Ticket, run.ticket_id)
    if ticket is None:
        return None
    order = order_for_customer_context(session, ticket.customer_id, ticket.order_id, ticket.id)
    customer = customer_repository.get_by_id(session, ticket.customer_id)
    if customer is None:
        return None
    return {
        "run_id": str(run.id),
        "authenticated_user_id": str(customer.user_id),
        "customer_id": str(ticket.customer_id),
        "ticket_id": str(ticket.id),
        "order_id": str(order.id),
        "policy_date": business_date_from_utc(order.purchased_at).isoformat(),
        "complaint_category": ComplaintCategory(ticket.category),
        "step_count": 0,
        "model_call_count": 0,
    }, ticket


def transition_run(
    session: Session,
    run: WorkflowRun,
    next_status: RunStatus,
    now: datetime,
    *,
    metrics: dict[str, object] | None = None,
    completed: bool = False,
) -> None:
    """Persist one validated state-machine transition and merge safe metrics."""
    run.status = transition_run_status(RunStatus(run.status), next_status).value
    run.updated_at = now
    if completed:
        run.completed_at = now
    if metrics:
        run.metrics = {**(run.metrics or {}), **metrics}
    session.flush()


def record_run_metrics(
    session: Session, run: WorkflowRun, now: datetime, metrics: dict[str, object]
) -> None:
    """Update safe metrics without inventing a RUNNING-to-RUNNING transition."""
    if RunStatus(run.status) is not RunStatus.RUNNING:
        raise ValueError("metrics-only updates require a running workflow")
    run.updated_at = now
    if metrics:
        run.metrics = {**(run.metrics or {}), **metrics}
    session.flush()


def apply_ticket_status_from_workflow(
    session: Session,
    ticket: Ticket,
    state: WorkflowState,
    now: datetime,
) -> None:
    """Map only verified workflow outcomes through ticket_service and its state machine."""
    current = TicketStatus(ticket.status)
    if current is not TicketStatus.INVESTIGATING:
        return
    if _has_approval_interrupt(state):
        return
    if state.get("run_status") == "waiting_for_customer_info" or state.get("__interrupt__"):
        change_ticket_status(session, ticket.id, current, TicketStatus.NEEDS_INFORMATION, now)
        return
    if state.get("run_status") == RunStatus.ESCALATED.value:
        change_ticket_status(session, ticket.id, current, TicketStatus.ESCALATED, now)
        return
    outcome = state.get("eligibility_outcome")
    if outcome is None:
        return
    outcome_value = getattr(outcome, "value", outcome)
    targets = {
        "INELIGIBLE": TicketStatus.NOT_ELIGIBLE,
        "NOT_YET_ELIGIBLE": TicketStatus.WAITING,
        "ESCALATE": TicketStatus.ESCALATED,
    }
    target = targets.get(str(outcome_value))
    if target is not None:
        change_ticket_status(session, ticket.id, current, target, now)


def checked_clock(clock: Clock) -> datetime:
    value = clock.now_utc()
    if value.tzinfo is None:
        raise ValueError("workflow timestamps must be timezone-aware")
    return value


def _has_approval_interrupt(state: WorkflowState) -> bool:
    """Keep approval pauses from being mistaken for customer-information waits."""
    interrupts = state.get("__interrupt__")
    if not interrupts:
        return False
    values = interrupts if isinstance(interrupts, (tuple, list)) else (interrupts,)
    for item in values:
        value = getattr(item, "value", item)
        if isinstance(value, Mapping) and value.get("kind") == "approval":
            return True
    return False
