"""Public evidence metadata returned by customer evidence endpoints."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: Literal["photo"]
    original_name: str
    content_type: Literal["image/jpeg", "image/png"]
    size_bytes: int
    created_at: datetime
