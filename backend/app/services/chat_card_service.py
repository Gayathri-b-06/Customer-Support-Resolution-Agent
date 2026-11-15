"""Build customer chat cards from verified facts and fixed status wording."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

from app.clients.models import TrackingResult
from app.domain.enums import RefundOperationStatus, TicketStatus
from app.domain.status_messages import (
    DAMAGE_PHOTO_REQUEST_DETAIL,
    customer_status_message,
)
from app.schemas.chat_cards import (
    OrderCardPayload,
    OrderPickerCardPayload,
    OrderPickerItem,
    RefundProposalCardPayload,
    StatusCardPayload,
    validate_card_payload,
)
from app.tools.results import OrderData

SHIPPING_LIMITATION = (
    "Shipping details are unavailable, so I cannot verify the current shipment status."
)


@dataclass(frozen=True)
class BuiltChatCard:
    card_type: str
    body: str
    payload: dict[str, object]


def build_order_card(
    order: OrderData,
    *,
    ticket_status: TicketStatus,
    status_detail: str | None = None,
    tracking: TrackingResult | None,
) -> BuiltChatCard:
    """Use the owned order plus verified tracking, or state the shipping limitation."""
    limitation = SHIPPING_LIMITATION if tracking is None else None
    status_text = customer_status_message(ticket_status, detail=status_detail)
    product_name = ", ".join(item.product_name for item in order.items)
    payload = OrderCardPayload(
        order_id=order.display_id,
        product_name=product_name,
        amount_minor=order.paid_amount_minor,
        currency="INR",
        shipment_status=None if tracking is None else tracking.status,
        carrier=None if tracking is None else tracking.carrier,
        tracking_reference=None if tracking is None else tracking.tracking_reference,
        estimated_delivery=None if tracking is None else tracking.estimated_delivery,
        shipping_limitation=limitation,
        ticket_status=ticket_status,
        status_text=status_text,
    )
    return _card("order_card", status_text, payload)


def build_order_picker(orders: tuple[OrderData, ...]) -> BuiltChatCard:
    """Build a picker from a list already filtered to the signed-in customer."""
    payload = OrderPickerCardPayload(
        orders=tuple(
            OrderPickerItem(
                order_id=order.display_id,
                product_name=", ".join(item.product_name for item in order.items),
                amount_minor=order.paid_amount_minor,
                currency="INR",
            )
            for order in orders
        )
    )
    body = customer_status_message(TicketStatus.INVESTIGATING)
    return _card("order_picker", body, payload)


def build_refund_proposal_card(amount_minor: int) -> BuiltChatCard:
    """Show the code-computed draft amount while the ticket is still investigating."""
    status_text = customer_status_message(TicketStatus.INVESTIGATING)
    payload = RefundProposalCardPayload(
        amount_minor=amount_minor,
        currency="INR",
        ticket_status=TicketStatus.INVESTIGATING.value,
        status_text=cast(
            Literal["Checking your order and our return policy."], status_text
        ),
    )
    return _card("refund_proposal", status_text, payload)


def build_upload_request_card(
    max_size_bytes: int, allowed_types: tuple[str, ...]
) -> BuiltChatCard:
    """Ask for required photo evidence using the selected policy's upload limits."""
    status_text = customer_status_message(
        TicketStatus.NEEDS_INFORMATION, detail=DAMAGE_PHOTO_REQUEST_DETAIL
    )
    payload = {
        "required_kind": "photo",
        "max_size_bytes": max_size_bytes,
        "allowed_types": allowed_types,
        "ticket_status": TicketStatus.NEEDS_INFORMATION.value,
        "status_text": status_text,
    }
    return _card("upload_request", status_text, payload)


def build_status_card(
    ticket_status: TicketStatus,
    *,
    detail: str | None = None,
    refund_status: RefundOperationStatus | None = None,
    amount_minor: int | None = None,
    approval_expired: bool = False,
) -> BuiltChatCard:
    """Build a status card only with the exact text supplied by the status template."""
    status_text = customer_status_message(
        ticket_status,
        refund_status=refund_status,
        amount_paise=amount_minor,
        detail=detail,
        approval_expired=approval_expired,
    )
    payload = StatusCardPayload(ticket_status=ticket_status, status_text=status_text)
    return _card("status_card", status_text, payload)


def _card(card_type: str, body: str, payload: object) -> BuiltChatCard:
    validated = validate_card_payload(card_type, payload)
    return BuiltChatCard(card_type=card_type, body=body, payload=validated)
