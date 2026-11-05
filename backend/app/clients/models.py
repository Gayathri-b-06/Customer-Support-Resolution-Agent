"""Typed values returned by the payment, shipping, and ticketing clients."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from app.domain.enums import TicketStatus


class RefundStatus(StrEnum):
    ACCEPTED = "accepted"
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class RefundResult(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    provider_reference: StrictStr = Field(min_length=1)
    status: RefundStatus
    amount_minor: StrictInt
    currency: Literal["INR"]


class RefundProviderResponse(RefundResult):
    order_reference: StrictStr
    return_reference: StrictStr


class TrackingEvent(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    status: StrictStr
    occurred_at: datetime | None = None
    description: StrictStr | None = None


class TrackingResult(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    order_reference: StrictStr
    status: Literal["processing", "in_transit", "delivered"]
    carrier: StrictStr
    tracking_reference: StrictStr
    estimated_delivery: datetime | None = None
    last_update: datetime | None = None
    events: tuple[TrackingEvent, ...] = ()


class TicketResult(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    display_id: StrictStr
    status: TicketStatus
    note: StrictStr | None
