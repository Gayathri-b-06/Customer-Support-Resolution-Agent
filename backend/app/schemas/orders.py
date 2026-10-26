"""Typed responses for customer order reads."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class OrderItemResponse(BaseModel):
    product_name: str
    quantity: int
    paid_amount_minor: int


class OrderResponse(BaseModel):
    display_id: str
    status: str
    shipment_status: str
    currency: str
    paid_amount_minor: int
    delivered_at: datetime | None
    estimated_delivery: datetime | None
    items: list[OrderItemResponse]

    model_config = ConfigDict(from_attributes=True)


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int
    limit: int
    offset: int
