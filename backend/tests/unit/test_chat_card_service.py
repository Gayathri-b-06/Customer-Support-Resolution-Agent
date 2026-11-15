"""Card builders return closed payloads made from verified synthetic facts."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.clients.models import TrackingResult
from app.domain.enums import TicketStatus
from app.domain.status_messages import (
    DAMAGE_PHOTO_REQUEST_DETAIL,
    customer_status_message,
)
from app.schemas.chat_cards import (
    CARD_PAYLOAD_MODELS,
    RefundProposalCardPayload,
    validate_card_payload,
)
from app.services.chat_card_service import (
    SHIPPING_LIMITATION,
    build_order_card,
    build_order_picker,
    build_refund_proposal_card,
    build_status_card,
    build_upload_request_card,
)
from app.tools.results import OrderData, OrderItemData


def _order(
    display_id: str = "ORD102", product_name: str = "Synthetic headphones"
) -> OrderData:
    return OrderData(
        display_id=display_id,
        order_status="delivered",
        shipment_status="delivered",
        carrier="Synthetic Post",
        tracking_reference="TRACK-SYNTHETIC",
        estimated_delivery=datetime(2026, 10, 21, tzinfo=UTC),
        currency="INR",
        paid_amount_minor=249900,
        items=(
            OrderItemData(
                product_name=product_name,
                quantity=1,
                paid_amount_minor=249900,
            ),
        ),
    )


def test_every_supported_card_has_a_closed_schema() -> None:
    assert set(CARD_PAYLOAD_MODELS) == {
        "order_card",
        "order_picker",
        "refund_proposal",
        "upload_request",
        "status_card",
    }
    for model in CARD_PAYLOAD_MODELS.values():
        schema = model.model_json_schema()
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])


def test_order_card_uses_verified_tracking_or_safe_limitation() -> None:
    result = build_order_card(
        _order(),
        ticket_status=TicketStatus.RESOLVED,
        status_detail="Your order ORD102 is currently delivered.",
        tracking=None,
    )

    assert result.card_type == "order_card"
    assert result.payload["amount_minor"] == 249900
    assert result.payload["shipment_status"] is None
    assert result.payload["shipping_limitation"] == SHIPPING_LIMITATION
    assert result.body == result.payload["status_text"]

    tracking = TrackingResult(
        order_reference="ORD102",
        status="in_transit",
        carrier="Synthetic Post",
        tracking_reference="TRACK-SYNTHETIC",
        estimated_delivery=datetime(2026, 10, 21, tzinfo=UTC),
    )
    with_tracking = build_order_card(
        _order(),
        ticket_status=TicketStatus.RESOLVED,
        status_detail="Your order ORD102 is in transit.",
        tracking=tracking,
    )
    assert with_tracking.payload["shipment_status"] == "in_transit"
    assert with_tracking.payload["shipping_limitation"] is None


def test_order_picker_contains_only_the_supplied_verified_orders() -> None:
    result = build_order_picker((_order(), _order("ORD103", "Synthetic keyboard")))
    rows = result.payload["orders"]
    assert isinstance(rows, list)
    assert [row["order_id"] for row in rows] == ["ORD102", "ORD103"]
    assert all(row["currency"] == "INR" for row in rows)


def test_refund_draft_card_uses_code_amount_and_investigating_template() -> None:
    result = build_refund_proposal_card(125000)

    assert result.card_type == "refund_proposal"
    assert result.payload == {
        "amount_minor": 125000,
        "currency": "INR",
        "ticket_status": "investigating",
        "status_text": customer_status_message(TicketStatus.INVESTIGATING),
    }
    assert "awaiting approval" not in result.body.lower()
    with pytest.raises(ValidationError):
        RefundProposalCardPayload(
            amount_minor=True,
            currency="INR",
            ticket_status="investigating",
            status_text="Checking your order and our return policy.",
        )


def test_upload_and_status_cards_use_policy_values_and_status_templates() -> None:
    upload = build_upload_request_card(5_242_880, ("image/jpeg", "image/png"))
    assert upload.card_type == "upload_request"
    assert upload.payload["max_size_bytes"] == 5_242_880
    assert upload.payload["status_text"] == customer_status_message(
        TicketStatus.NEEDS_INFORMATION,
        detail=DAMAGE_PHOTO_REQUEST_DETAIL,
    )

    status = build_status_card(
        TicketStatus.ESCALATED,
    )
    assert status.payload["status_text"] == customer_status_message(
        TicketStatus.ESCALATED
    )


def test_card_validation_rejects_extra_fields_and_preserves_untrusted_text_as_data() -> None:
    malicious_product = "<img onerror=alert(1)>"
    card = build_order_card(
        _order(product_name=malicious_product),
        ticket_status=TicketStatus.RESOLVED,
        status_detail="Your order ORD102 is delivered.",
        tracking=None,
    )
    assert card.payload["product_name"] == malicious_product

    invalid: dict[str, object] = {
        "order_id": "ORD102",
        "product_name": "Synthetic headphones",
        "amount_minor": 249900,
        "currency": "INR",
        "shipment_status": None,
        "carrier": None,
        "tracking_reference": None,
        "estimated_delivery": None,
        "shipping_limitation": SHIPPING_LIMITATION,
        "ticket_status": "resolved",
        "status_text": "Your order ORD102 is delivered.",
        "sender_role": "customer",
    }
    with pytest.raises(ValidationError):
        validate_card_payload("order_card", invalid)


def test_phase2_refund_card_does_not_use_the_awaiting_approval_template() -> None:
    assert (
        customer_status_message(TicketStatus.AWAITING_REVIEW)
        == "Your refund request is awaiting approval."
    )
    draft = build_refund_proposal_card(249900)
    assert draft.payload["status_text"] != customer_status_message(
        TicketStatus.AWAITING_REVIEW
    )
