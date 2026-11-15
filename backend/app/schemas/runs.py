"""Public, owner-scoped workflow run status."""

from uuid import UUID

from pydantic import BaseModel

from app.domain.enums import RunStatus, TicketStatus


class RunStatusResponse(BaseModel):
    run_id: UUID
    status: RunStatus
    ticket_display_id: str
    ticket_status: TicketStatus
