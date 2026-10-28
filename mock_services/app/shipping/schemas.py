"""Typed tracking response from the synthetic shipping provider."""

from typing import Literal

from pydantic import BaseModel


class ShippingResponse(BaseModel):
    order_reference: str
    status: Literal["processing", "in_transit", "delivered"]
    carrier: str
    tracking_reference: str
