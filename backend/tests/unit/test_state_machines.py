"""Tests for allowed and rejected domain state transitions."""

import pytest

from app.domain.enums import RefundOperationStatus, RunStatus, TicketStatus
from app.domain.state_machines import (
    REFUND_OPERATION_TRANSITIONS,
    RUN_STATUS_TRANSITIONS,
    TICKET_STATUS_TRANSITIONS,
    InvalidStateTransitionError,
    is_refund_amount_reserved,
    transition_refund_operation,
    transition_run_status,
    transition_ticket_status,
)


@pytest.mark.parametrize("current_status", list(RefundOperationStatus))
@pytest.mark.parametrize("next_status", list(RefundOperationStatus))
def test_refund_operation_transition_table(
    current_status: RefundOperationStatus, next_status: RefundOperationStatus
) -> None:
    if next_status in REFUND_OPERATION_TRANSITIONS[current_status]:
        assert transition_refund_operation(current_status, next_status) is next_status
    else:
        with pytest.raises(InvalidStateTransitionError):
            transition_refund_operation(current_status, next_status)


@pytest.mark.parametrize("status", list(RefundOperationStatus))
def test_refund_amount_reservation_states(status: RefundOperationStatus) -> None:
    expected = status in {
        RefundOperationStatus.RESERVED,
        RefundOperationStatus.SUBMITTED,
        RefundOperationStatus.PROCESSING,
        RefundOperationStatus.UNKNOWN,
        RefundOperationStatus.PENDING_RECONCILIATION,
    }
    assert is_refund_amount_reserved(status) is expected


@pytest.mark.parametrize("current_status", list(TicketStatus))
@pytest.mark.parametrize("next_status", list(TicketStatus))
def test_ticket_transition_table(
    current_status: TicketStatus, next_status: TicketStatus
) -> None:
    if next_status in TICKET_STATUS_TRANSITIONS[current_status]:
        assert transition_ticket_status(current_status, next_status) is next_status
    else:
        with pytest.raises(InvalidStateTransitionError):
            transition_ticket_status(current_status, next_status)


@pytest.mark.parametrize("current_status", list(RunStatus))
@pytest.mark.parametrize("next_status", list(RunStatus))
def test_run_transition_table(current_status: RunStatus, next_status: RunStatus) -> None:
    if next_status in RUN_STATUS_TRANSITIONS[current_status]:
        assert transition_run_status(current_status, next_status) is next_status
    else:
        with pytest.raises(InvalidStateTransitionError):
            transition_run_status(current_status, next_status)
