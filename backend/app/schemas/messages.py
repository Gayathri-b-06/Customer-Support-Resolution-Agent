"""Typed request and response models for ticket message endpoints."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.enums import MessageSenderRole
from app.schemas.message_body import CustomerMessageBody


class CustomerMessageCreateRequest(BaseModel):
    body: CustomerMessageBody

    model_config = ConfigDict(extra="forbid")


class MessageResponse(BaseModel):
    id: UUID
    sender_role: MessageSenderRole
    body: str
    card_type: str | None
    card_payload: dict[str, object] | None
    attachment_id: UUID | None
    created_at: datetime


class MessageListResponse(BaseModel):
    items: list[MessageResponse]
    total: int
    limit: int
    offset: int


InternalMessageSender = Literal["agent", "system"]
