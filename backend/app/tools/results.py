"""Strict request models and structured outputs shared by agent tools."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from app.domain.enums import (
    ComplaintCategory,
    InspectionStatus,
    MessageSenderRole,
    ReturnStatus,
    TicketStatus,
)
from app.schemas.message_body import CustomerMessageBody


class StrictToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EmptyToolInput(StrictToolInput):
    """A strict empty JSON object for tools whose inputs come from run context."""


@dataclass(frozen=True)
class ToolSuccess[DataT: BaseModel]:
    data: DataT
    success: Literal[True] = True

    def model_dump(self) -> dict[str, object]:
        return {"success": self.success, "data": self.data.model_dump(mode="json")}


class ToolFailure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    success: Literal[False] = False
    error_code: StrictStr = Field(min_length=1)
    retryable: bool
    message: StrictStr = Field(min_length=1)


class OrderItemData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    product_name: StrictStr
    quantity: StrictInt
    paid_amount_minor: StrictInt


class OrderData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    display_id: StrictStr
    order_status: StrictStr
    shipment_status: StrictStr
    carrier: StrictStr
    tracking_reference: StrictStr
    estimated_delivery: datetime | None
    currency: Literal["INR"]
    paid_amount_minor: StrictInt
    items: tuple[OrderItemData, ...]


class ReturnStatusData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    status: ReturnStatus
    inspection_status: InspectionStatus
    requested_at: datetime | None
    received_at: datetime | None


class RefundOperationData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    status: StrictStr
    amount_minor: StrictInt
    currency: StrictStr


class RefundStatusData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operations: tuple[RefundOperationData, ...]


class PolicyPassageData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    document: StrictStr
    version: StrictStr
    section: StrictStr
    content: StrictStr


class PolicySearchData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    passages: tuple[PolicyPassageData, ...]
    keyword_only: bool


class TicketData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    display_id: StrictStr
    category: ComplaintCategory
    status: TicketStatus
    summary: StrictStr
    created_at: datetime
    updated_at: datetime


class SavedMessageData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sender_role: MessageSenderRole
    body: StrictStr
    card_type: StrictStr | None
    card_payload: dict[str, object] | None
    created_at: datetime


class TicketMessagesData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    messages: tuple[SavedMessageData, ...]


class PostedMessageData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sender_role: Literal["agent"] = "agent"
    body: StrictStr
    created_at: datetime


class SearchPolicyInput(StrictToolInput):
    query: StrictStr = Field(min_length=1, max_length=4000)


class PostTicketMessageInput(StrictToolInput):
    body: CustomerMessageBody
