"""Typed public responses for the reviewer all-tickets listing."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.domain.enums import ComplaintCategory, TicketStatus


class ReviewerTicketItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_id: str
    category: ComplaintCategory
    order_display_id: str
    customer_name: str
    status: TicketStatus
    updated_at: datetime


class ReviewerTicketListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReviewerTicketItem]
    total: int
    limit: int
    offset: int
