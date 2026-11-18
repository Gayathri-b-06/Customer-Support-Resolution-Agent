"""Fixed customer-facing status messages from PRD section 11.5."""

from app.domain.enums import ReasonCode, RefundOperationStatus, TicketStatus
from app.domain.money import format_inr_paise

DAMAGE_PHOTO_REQUEST_DETAIL = "Please upload a photo of the damage to continue."
CUSTOMER_INFORMATION_REQUEST_DETAIL = "Please provide the missing information so I can continue."
ORDER_STATUS_ANSWER_TEMPLATE = (
    "Latest verified order status: {order_status}. Source: order record. "
    "Latest verified shipment status: {shipment_status}. Source: shipping service."
)

_ELIGIBILITY_DETAILS = {
    ReasonCode.RETURN_WINDOW_EXPIRED: "The return window has passed.",
    ReasonCode.RETURN_IN_TRANSIT: "Your return is in transit.",
    ReasonCode.RETURN_NOT_RECEIVED: "Your return has not been received yet.",
}
_UNVERIFIED_ELIGIBILITY_DETAIL = (
    "We could not verify the required information. A support specialist will review your case."
)


def eligibility_status_detail(reason: ReasonCode | None) -> str:
    """Return fixed customer wording for a rule outcome; never use model text here."""
    if reason is None:
        return _UNVERIFIED_ELIGIBILITY_DETAIL
    return _ELIGIBILITY_DETAILS.get(reason, _UNVERIFIED_ELIGIBILITY_DETAIL)


def order_status_answer_message(order_status: str, shipment_status: str) -> str:
    """Return fixed wording for a verified order and shipping status answer."""
    return ORDER_STATUS_ANSWER_TEMPLATE.format(
        order_status=order_status,
        shipment_status=shipment_status,
    )


class StatusMessageError(ValueError):
    """Raised when verified state cannot produce an allowed customer status message."""


def customer_status_message(
    ticket_status: TicketStatus,
    refund_status: RefundOperationStatus | None = None,
    amount_paise: int | None = None,
    detail: str | None = None,
    approval_expired: bool = False,
) -> str:
    """Return the fixed wording permitted for the verified ticket and refund state."""
    if ticket_status is TicketStatus.RECEIVED:
        return "Received"
    if ticket_status is TicketStatus.INVESTIGATING:
        return "Checking your order and our return policy."
    if ticket_status is TicketStatus.NEEDS_INFORMATION:
        return _require_detail(ticket_status, detail)
    if ticket_status is TicketStatus.AWAITING_REVIEW:
        if approval_expired:
            return "Your request is awaiting review."
        return "Your refund request is awaiting approval."
    if ticket_status is TicketStatus.PROCESSING:
        if refund_status in {RefundOperationStatus.RESERVED, RefundOperationStatus.SUBMITTED}:
            return "Your refund was approved and is being sent to the payment service."
        if refund_status is RefundOperationStatus.PROCESSING:
            return "The payment service accepted your refund request. Processing is still pending."
    if ticket_status is TicketStatus.BEING_CHECKED and refund_status in {
        RefundOperationStatus.UNKNOWN,
        RefundOperationStatus.PENDING_RECONCILIATION,
    }:
        return "We couldn't confirm the refund outcome yet. The case is being checked."
    if ticket_status is TicketStatus.RESOLVED:
        if refund_status is RefundOperationStatus.SUCCEEDED and amount_paise is not None:
            formatted_amount = format_inr_paise(amount_paise)
            return f"Your refund of {formatted_amount} was confirmed by the payment service."
        return _require_detail(ticket_status, detail)
    if ticket_status is TicketStatus.NOT_APPROVED:
        message = "Your refund request was not approved."
        return f"{message} {detail}" if detail else message
    if ticket_status is TicketStatus.NOT_ELIGIBLE:
        return _require_detail(ticket_status, detail)
    if ticket_status is TicketStatus.WAITING:
        return _require_detail(ticket_status, detail)
    if ticket_status is TicketStatus.ESCALATED:
        return "A support specialist is reviewing your case."
    if ticket_status is TicketStatus.FAILED and refund_status is RefundOperationStatus.FAILED:
        return "We couldn't complete your refund. A specialist will follow up."
    raise StatusMessageError("ticket and refund statuses do not have an allowed message")


def _require_detail(ticket_status: TicketStatus, detail: str | None) -> str:
    if detail:
        return detail
    raise StatusMessageError(f"{ticket_status} requires a verified detail")
