"""Tests for customer wording that is constrained by verified state."""

import pytest

from app.domain.enums import ReasonCode, RefundOperationStatus, TicketStatus
from app.domain.status_messages import (
    StatusMessageError,
    customer_status_message,
    eligibility_status_detail,
)


@pytest.mark.parametrize(
    ("ticket_status", "refund_status", "amount_paise", "detail", "approval_expired", "expected"),
    [
        (TicketStatus.RECEIVED, None, None, None, False, "Received"),
        (
            TicketStatus.INVESTIGATING,
            None,
            None,
            None,
            False,
            "Checking your order and our return policy.",
        ),
        (
            TicketStatus.NEEDS_INFORMATION,
            None,
            None,
            "Please upload a photo.",
            False,
            "Please upload a photo.",
        ),
        (
            TicketStatus.AWAITING_REVIEW,
            None,
            None,
            None,
            False,
            "Your refund request is awaiting approval.",
        ),
        (
            TicketStatus.AWAITING_REVIEW,
            None,
            None,
            None,
            True,
            "Your request is awaiting review.",
        ),
        (
            TicketStatus.PROCESSING,
            RefundOperationStatus.RESERVED,
            None,
            None,
            False,
            "Your refund was approved and is being sent to the payment service.",
        ),
        (
            TicketStatus.PROCESSING,
            RefundOperationStatus.PROCESSING,
            None,
            None,
            False,
            "The payment service accepted your refund request. Processing is still pending.",
        ),
        (
            TicketStatus.BEING_CHECKED,
            RefundOperationStatus.UNKNOWN,
            None,
            None,
            False,
            "We couldn't confirm the refund outcome yet. The case is being checked.",
        ),
        (
            TicketStatus.RESOLVED,
            RefundOperationStatus.SUCCEEDED,
            249900,
            None,
            False,
            "Your refund of ₹2,499 was confirmed by the payment service.",
        ),
        (
            TicketStatus.NOT_APPROVED,
            None,
            None,
            "The item condition was not verified.",
            False,
            "Your refund request was not approved. The item condition was not verified.",
        ),
        (
            TicketStatus.NOT_ELIGIBLE,
            None,
            None,
            "The return window has passed.",
            False,
            "The return window has passed.",
        ),
        (
            TicketStatus.WAITING,
            None,
            None,
            "Your return is in transit.",
            False,
            "Your return is in transit.",
        ),
        (
            TicketStatus.ESCALATED,
            None,
            None,
            None,
            False,
            "A support specialist is reviewing your case.",
        ),
        (
            TicketStatus.FAILED,
            RefundOperationStatus.FAILED,
            None,
            None,
            False,
            "We couldn't complete your refund. A specialist will follow up.",
        ),
    ],
)
def test_customer_status_messages(
    ticket_status: TicketStatus,
    refund_status: RefundOperationStatus | None,
    amount_paise: int | None,
    detail: str | None,
    approval_expired: bool,
    expected: str,
) -> None:
    assert (
        customer_status_message(
            ticket_status, refund_status, amount_paise, detail, approval_expired
        )
        == expected
    )


@pytest.mark.parametrize(
    ("ticket_status", "refund_status"),
    [
        (TicketStatus.PROCESSING, None),
        (TicketStatus.BEING_CHECKED, RefundOperationStatus.FAILED),
        (TicketStatus.FAILED, RefundOperationStatus.UNKNOWN),
    ],
)
def test_customer_status_message_rejects_invalid_state_combinations(
    ticket_status: TicketStatus, refund_status: RefundOperationStatus | None
) -> None:
    with pytest.raises(StatusMessageError):
        customer_status_message(ticket_status, refund_status)


@pytest.mark.parametrize(
    "ticket_status",
    [TicketStatus.NEEDS_INFORMATION, TicketStatus.NOT_ELIGIBLE, TicketStatus.WAITING],
)
def test_detail_statuses_require_verified_detail(ticket_status: TicketStatus) -> None:
    with pytest.raises(StatusMessageError, match="requires a verified detail"):
        customer_status_message(ticket_status)


def test_refund_completion_wording_requires_a_succeeded_operation() -> None:
    with pytest.raises(StatusMessageError):
        customer_status_message(TicketStatus.RESOLVED, RefundOperationStatus.PROCESSING, 249900)


def test_only_succeeded_refund_resolution_uses_completed_or_confirmed_wording() -> None:
    messages = [
        customer_status_message(TicketStatus.RECEIVED),
        customer_status_message(TicketStatus.INVESTIGATING),
        customer_status_message(TicketStatus.NEEDS_INFORMATION, detail="Please upload a photo."),
        customer_status_message(TicketStatus.AWAITING_REVIEW),
        customer_status_message(TicketStatus.PROCESSING, RefundOperationStatus.RESERVED),
        customer_status_message(TicketStatus.PROCESSING, RefundOperationStatus.PROCESSING),
        customer_status_message(TicketStatus.BEING_CHECKED, RefundOperationStatus.UNKNOWN),
        customer_status_message(TicketStatus.NOT_APPROVED),
        customer_status_message(TicketStatus.NOT_ELIGIBLE, detail="The return window has passed."),
        customer_status_message(TicketStatus.WAITING, detail="Your return is in transit."),
        customer_status_message(TicketStatus.ESCALATED),
        customer_status_message(TicketStatus.FAILED, RefundOperationStatus.FAILED),
    ]

    assert all("completed" not in message.casefold() for message in messages)
    assert all("confirmed" not in message.casefold() for message in messages)
    succeeded_message = customer_status_message(
        TicketStatus.RESOLVED, RefundOperationStatus.SUCCEEDED, 249900
    )
    assert "confirmed" in succeeded_message.casefold()


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        (ReasonCode.RETURN_WINDOW_EXPIRED, "The return window has passed."),
        (ReasonCode.RETURN_IN_TRANSIT, "Your return is in transit."),
        (ReasonCode.RETURN_NOT_RECEIVED, "Your return has not been received yet."),
        (
            None,
            "We could not verify the required information. "
            "A support specialist will review your case.",
        ),
    ],
)
def test_eligibility_details_use_fixed_customer_wording(
    reason: ReasonCode | None, expected: str
) -> None:
    assert eligibility_status_detail(reason) == expected
