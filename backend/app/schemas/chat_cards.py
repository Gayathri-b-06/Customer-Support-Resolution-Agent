"""Closed, typed payloads for cards saved in customer conversations."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from app.domain.enums import TicketStatus


class ChatCardPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class OrderCardPayload(ChatCardPayload):
    order_id: StrictStr = Field(min_length=1, max_length=64)
    product_name: StrictStr = Field(min_length=1, max_length=255)
    amount_minor: StrictInt = Field(ge=0)
    currency: Literal["INR"]
    shipment_status: Literal["processing", "in_transit", "delivered"] | None
    carrier: StrictStr | None
    tracking_reference: StrictStr | None
    estimated_delivery: datetime | None
    shipping_limitation: StrictStr | None
    ticket_status: TicketStatus
    status_text: StrictStr = Field(min_length=1, max_length=500)


class OrderPickerItem(ChatCardPayload):
    order_id: StrictStr = Field(min_length=1, max_length=64)
    product_name: StrictStr = Field(min_length=1, max_length=255)
    amount_minor: StrictInt = Field(ge=0)
    currency: Literal["INR"]


class OrderPickerCardPayload(ChatCardPayload):
    orders: tuple[OrderPickerItem, ...] = Field(min_length=1, max_length=100)


class RefundProposalCardPayload(ChatCardPayload):
    amount_minor: StrictInt = Field(ge=0)
    currency: Literal["INR"]
    ticket_status: Literal["investigating"]
    status_text: Literal["Checking your order and our return policy."]


class UploadRequestCardPayload(ChatCardPayload):
    required_kind: Literal["photo"]
    max_size_bytes: StrictInt = Field(gt=0)
    allowed_types: tuple[Literal["image/jpeg", "image/png"], ...] = Field(
        min_length=1
    )
    ticket_status: Literal["needs_information"]
    status_text: StrictStr = Field(min_length=1, max_length=500)


class StatusCardPayload(ChatCardPayload):
    ticket_status: TicketStatus
    status_text: StrictStr = Field(min_length=1, max_length=500)


CARD_PAYLOAD_MODELS: dict[str, type[ChatCardPayload]] = {
    "order_card": OrderCardPayload,
    "order_picker": OrderPickerCardPayload,
    "refund_proposal": RefundProposalCardPayload,
    "upload_request": UploadRequestCardPayload,
    "status_card": StatusCardPayload,
}


def validate_card_payload(card_type: str, payload: object) -> dict[str, object]:
    """Validate a card with its closed payload model before it is stored."""
    model = CARD_PAYLOAD_MODELS.get(card_type)
    if model is None:
        raise ValueError("Unknown chat card type")
    json_value = (
        payload.model_dump(mode="json")
        if isinstance(payload, BaseModel)
        else payload
    )
    parsed = model.model_validate_json(json.dumps(json_value, ensure_ascii=False))
    return parsed.model_dump(mode="json")
