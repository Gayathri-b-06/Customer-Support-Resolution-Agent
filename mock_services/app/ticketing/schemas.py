"""Ticketing mock request and response models."""

import json
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

STATUS_FILE = Path(__file__).with_name("ticket_statuses.json")
TICKET_STATUSES = tuple(json.loads(STATUS_FILE.read_text(encoding="utf-8")))


class TicketUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    status: StrictStr
    note: Annotated[StrictStr, Field(max_length=4000)] | None = None

    @field_validator("status")
    @classmethod
    def status_is_supported(cls, value: str) -> str:
        if value not in TICKET_STATUSES:
            raise ValueError("unsupported ticket status")
        return value


class TicketResponse(BaseModel):
    display_id: str
    status: str
    note: str | None
