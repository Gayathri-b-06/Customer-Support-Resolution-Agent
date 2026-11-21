"""Pure state-transition rules for refund operations, tickets, and workflow runs."""

from collections.abc import Mapping

from app.domain.enums import RefundOperationStatus, RunStatus, TicketStatus


class InvalidStateTransitionError(ValueError):
    """Raised when code attempts a transition that the product rules do not allow."""


REFUND_OPERATION_TRANSITIONS: Mapping[RefundOperationStatus, frozenset[RefundOperationStatus]] = {
    RefundOperationStatus.CREATED: frozenset(
        {RefundOperationStatus.RESERVED, RefundOperationStatus.CANCELLED}
    ),
    RefundOperationStatus.RESERVED: frozenset(
        {RefundOperationStatus.SUBMITTED, RefundOperationStatus.CANCELLED}
    ),
    RefundOperationStatus.SUBMITTED: frozenset(
        {
            RefundOperationStatus.PROCESSING,
            RefundOperationStatus.SUCCEEDED,
            RefundOperationStatus.FAILED,
            RefundOperationStatus.UNKNOWN,
        }
    ),
    RefundOperationStatus.PROCESSING: frozenset(
        {
            RefundOperationStatus.SUCCEEDED,
            RefundOperationStatus.FAILED,
            RefundOperationStatus.UNKNOWN,
        }
    ),
    RefundOperationStatus.UNKNOWN: frozenset({RefundOperationStatus.PENDING_RECONCILIATION}),
    RefundOperationStatus.PENDING_RECONCILIATION: frozenset(
        {
            RefundOperationStatus.PROCESSING,
            RefundOperationStatus.SUCCEEDED,
            RefundOperationStatus.FAILED,
        }
    ),
    RefundOperationStatus.SUCCEEDED: frozenset(),
    RefundOperationStatus.FAILED: frozenset(),
    RefundOperationStatus.CANCELLED: frozenset(),
}

TICKET_STATUS_TRANSITIONS: Mapping[TicketStatus, frozenset[TicketStatus]] = {
    TicketStatus.RECEIVED: frozenset({TicketStatus.INVESTIGATING}),
    TicketStatus.INVESTIGATING: frozenset(
        {
            TicketStatus.NEEDS_INFORMATION,
            TicketStatus.AWAITING_REVIEW,
            TicketStatus.NOT_ELIGIBLE,
            TicketStatus.WAITING,
            TicketStatus.ESCALATED,
            TicketStatus.RESOLVED,
        }
    ),
    TicketStatus.NEEDS_INFORMATION: frozenset({TicketStatus.INVESTIGATING}),
    TicketStatus.AWAITING_REVIEW: frozenset(
        {
            TicketStatus.AWAITING_REVIEW,
            TicketStatus.PROCESSING,
            TicketStatus.NOT_APPROVED,
            TicketStatus.ESCALATED,
        }
    ),
    TicketStatus.PROCESSING: frozenset(
        {TicketStatus.BEING_CHECKED, TicketStatus.RESOLVED, TicketStatus.FAILED}
    ),
    TicketStatus.BEING_CHECKED: frozenset(
        {
            TicketStatus.PROCESSING,
            TicketStatus.RESOLVED,
            TicketStatus.FAILED,
            TicketStatus.ESCALATED,
        }
    ),
    TicketStatus.WAITING: frozenset({TicketStatus.INVESTIGATING}),
    TicketStatus.NOT_APPROVED: frozenset(),
    TicketStatus.NOT_ELIGIBLE: frozenset(),
    TicketStatus.RESOLVED: frozenset(),
    TicketStatus.ESCALATED: frozenset(),
    TicketStatus.FAILED: frozenset(),
}

RUN_STATUS_TRANSITIONS: Mapping[RunStatus, frozenset[RunStatus]] = {
    RunStatus.ACCEPTED: frozenset({RunStatus.RUNNING}),
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.WAITING_FOR_CUSTOMER_INFO,
            RunStatus.WAITING_FOR_APPROVAL,
            RunStatus.AWAITING_RECONCILIATION,
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.ESCALATED,
        }
    ),
    RunStatus.WAITING_FOR_CUSTOMER_INFO: frozenset({RunStatus.RUNNING}),
    RunStatus.WAITING_FOR_APPROVAL: frozenset({RunStatus.RUNNING, RunStatus.COMPLETED}),
    RunStatus.AWAITING_RECONCILIATION: frozenset(
        {RunStatus.RUNNING, RunStatus.COMPLETED, RunStatus.FAILED}
    ),
    RunStatus.COMPLETED: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.ESCALATED: frozenset(),
}

RESERVED_REFUND_STATUSES = frozenset(
    {
        RefundOperationStatus.RESERVED,
        RefundOperationStatus.SUBMITTED,
        RefundOperationStatus.PROCESSING,
        RefundOperationStatus.UNKNOWN,
        RefundOperationStatus.PENDING_RECONCILIATION,
    }
)


def initial_ticket_status() -> TicketStatus:
    """Return the only status used when a customer first creates a ticket."""
    return TicketStatus.RECEIVED


def transition_refund_operation(
    current_status: RefundOperationStatus, next_status: RefundOperationStatus
) -> RefundOperationStatus:
    """Validate and return a refund transition from PRD section 11.4."""
    return _transition(REFUND_OPERATION_TRANSITIONS, current_status, next_status)


def transition_ticket_status(
    current_status: TicketStatus, next_status: TicketStatus
) -> TicketStatus:
    """Validate and return an owner-approved ticket transition."""
    return _transition(TICKET_STATUS_TRANSITIONS, current_status, next_status)


def transition_run_status(current_status: RunStatus, next_status: RunStatus) -> RunStatus:
    """Validate and return an owner-approved workflow-run transition."""
    return _transition(RUN_STATUS_TRANSITIONS, current_status, next_status)


def is_refund_amount_reserved(status: RefundOperationStatus) -> bool:
    """Return whether the refund amount still counts against the available balance."""
    return status in RESERVED_REFUND_STATUSES


def _transition[StatusType](
    transitions: Mapping[StatusType, frozenset[StatusType]],
    current_status: StatusType,
    next_status: StatusType,
) -> StatusType:
    if next_status not in transitions[current_status]:
        raise InvalidStateTransitionError(f"{current_status} cannot transition to {next_status}")
    return next_status
