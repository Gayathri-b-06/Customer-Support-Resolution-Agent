"""Typed ticket request and response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import ComplaintCategory, EvidenceKind, TicketStatus


class TicketCreateRequest(BaseModel):
    category: ComplaintCategory
    order_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)

    model_config = ConfigDict(extra="forbid")

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("message contains an unsupported character")
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("message must not be blank")
        return trimmed


class TicketCreateResponse(BaseModel):
    display_id: str
    category: ComplaintCategory
    status: TicketStatus
    status_text: str | None
    summary: str
    order_id: str
    created_at: datetime
    updated_at: datetime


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


class TicketStatusFilter(BaseModel):
    status: TicketStatus | None = None
