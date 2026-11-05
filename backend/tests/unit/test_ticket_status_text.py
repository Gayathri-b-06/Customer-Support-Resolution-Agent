"""PRD 11.5 is a data table; status text remains fixed and amount stays in paise."""

from typing import NamedTuple

import pytest

from app.domain.enums import RefundOperationStatus, RunStatus, TicketStatus
from app.services.ticket_service import ticket_status_text


class StatusRow(NamedTuple):
    situation: str
    run_status: str
    refund_status: RefundOperationStatus | None
    ticket_status: TicketStatus
    amount_paise: int | None
    detail: str | None
    approval_expired: bool
    customer_text: str
    reviewer_tab: str


# The reviewer tab is data for PRD 11.5; Phase 3 owns its actual behavior.
PRD_11_5_ROWS = (
    StatusRow(
        "complaint submitted", "accepted", None, TicketStatus.RECEIVED, None, None, False,
        "Received", "none",
    ),
    StatusRow(
        "investigating", "running", None, TicketStatus.INVESTIGATING, None, None, False,
        "Checking your order and our return policy.", "none",
    ),
    StatusRow(
        "information missing", "waiting_for_customer_info", None,
        TicketStatus.NEEDS_INFORMATION, None, "Please upload a photo.", False,
        "Please upload a photo.", "none",
    ),
    StatusRow(
        "proposal saved", "waiting_for_approval", None, TicketStatus.AWAITING_REVIEW,
        None, None, False, "Your refund request is awaiting approval.", "pending",
    ),
    StatusRow(
        "approved before provider reply", "running", RefundOperationStatus.RESERVED,
        TicketStatus.PROCESSING, None, None, False,
        "Your refund was approved and is being sent to the payment service.", "in progress",
    ),
    StatusRow(
        "provider accepted", "running", RefundOperationStatus.PROCESSING,
        TicketStatus.PROCESSING, None, None, False,
        "The payment service accepted your refund request. Processing is still pending.",
        "in progress",
    ),
    StatusRow(
        "provider did not reply", "awaiting_reconciliation", RefundOperationStatus.UNKNOWN,
        TicketStatus.BEING_CHECKED, None, None, False,
        "We couldn't confirm the refund outcome yet. The case is being checked.",
        "in progress",
    ),
    StatusRow(
        "provider confirmed", "completed", RefundOperationStatus.SUCCEEDED,
        TicketStatus.RESOLVED, 249900, None, False,
        "Your refund of ₹2,499 was confirmed by the payment service.", "completed",
    ),
    StatusRow(
        "reviewer rejected", "completed", None, TicketStatus.NOT_APPROVED, None,
        "The item condition was not verified.", False,
        "Your refund request was not approved. The item condition was not verified.",
        "rejected",
    ),
    StatusRow(
        "approval expired", "waiting_for_approval", None, TicketStatus.AWAITING_REVIEW,
        None, None, True, "Your request is awaiting review.", "pending",
    ),
    StatusRow(
        "rule says ineligible", "completed", None, TicketStatus.NOT_ELIGIBLE, None,
        "The return window has passed.", False, "The return window has passed.", "none",
    ),
    StatusRow(
        "return in transit", "completed", None, TicketStatus.WAITING, None,
        "Your return is in transit.", False, "Your return is in transit.", "none",
    ),
    StatusRow(
        "escalated", "escalated", None, TicketStatus.ESCALATED, None, None, False,
        "A support specialist is reviewing your case.", "pending",
    ),
    StatusRow(
        "refund failed", "failed", RefundOperationStatus.FAILED, TicketStatus.FAILED,
        None, None, False,
        "We couldn't complete your refund. A specialist will follow up.", "in progress",
    ),
    StatusRow(
        "order status answered", "completed", None, TicketStatus.RESOLVED, None,
        "Latest verified status and its source.", False,
        "Latest verified status and its source.", "none",
    ),
)


@pytest.mark.parametrize("row", PRD_11_5_ROWS, ids=[row.situation for row in PRD_11_5_ROWS])
def test_prd_11_5_customer_status_text_rows(row: StatusRow) -> None:
    assert RunStatus(row.run_status).value == row.run_status
    if row.amount_paise is not None:
        assert type(row.amount_paise) is int
    text = ticket_status_text(
        row.ticket_status,
        refund_status=row.refund_status,
        amount_paise=row.amount_paise,
        detail=row.detail,
        approval_expired=row.approval_expired,
    )
    assert text == row.customer_text
    if "completed" in text.casefold() or "confirmed" in text.casefold():
        assert row.ticket_status is TicketStatus.RESOLVED
        assert row.refund_status is RefundOperationStatus.SUCCEEDED
