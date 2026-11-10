"""Public evidence metadata returned by customer evidence endpoints."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.enums import EvidenceKind


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: Literal["photo"]
    original_name: str
    content_type: Literal["image/jpeg", "image/png"]
    size_bytes: int
    created_at: datetime


class EvidenceListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: EvidenceKind
    original_name: str
    content_type: str
    size_bytes: int
    created_at: datetime


class EvidenceListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[EvidenceListItem]
    total: int
    limit: int
    offset: int
