"""Public workflow run status and redacted timeline schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.domain.enums import RunStatus, TicketStatus


class RunStatusResponse(BaseModel):
    run_id: UUID
    status: RunStatus
    ticket_display_id: str
    ticket_status: TicketStatus


class RunEventItem(BaseModel):
    id: UUID
    label: str
    created_at: datetime
    payload: dict[str, object]


class RunEventsResponse(BaseModel):
    items: list[RunEventItem]
    total: int
    limit: int
    offset: int
