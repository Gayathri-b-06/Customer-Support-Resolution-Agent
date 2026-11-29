"""Typed ticket request and response schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import ComplaintCategory, EvidenceKind, RunStatus, TicketStatus
from app.schemas.message_body import CustomerMessageBody


class TicketCreateRequest(BaseModel):
    category: ComplaintCategory
    order_id: str = Field(min_length=1, max_length=64)
    message: CustomerMessageBody

    model_config = ConfigDict(extra="forbid")


class TicketCreateResponse(BaseModel):
    display_id: str
    category: ComplaintCategory
    status: TicketStatus
    status_text: str | None
    summary: str
    order_id: str
    created_at: datetime
    updated_at: datetime
    run_id: UUID | None = None
    run_status: RunStatus | None = None


class TicketListItem(BaseModel):
    display_id: str
    category: ComplaintCategory
    status: TicketStatus
    status_text: str | None
    summary: str | None
    order_id: str
    created_at: datetime
    updated_at: datetime


class TicketListResponse(BaseModel):
    items: list[TicketListItem]
    total: int
    limit: int
    offset: int


class EvidenceSummary(BaseModel):
    kind: EvidenceKind
    count: int


class TicketDetailResponse(TicketListItem):
    evidence: list[EvidenceSummary]
    run_id: UUID | None = None


class TicketStatusFilter(BaseModel):
    status: TicketStatus | None = None
