"""Typed request and response models for reviewer-only queue operations."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import (
    ComplaintCategory,
    ReasonCode,
    ReviewerDecision,
    ReviewerNoteKind,
    TicketStatus,
)


class ReviewerFlag(BaseModel):
    code: Literal["Expired", "Reconciling", "Failed", "Escalated"]
    reason_code: ReasonCode | None = None


class ReviewerQueueItem(BaseModel):
    item_type: Literal["approval", "escalation"]
    id: str
    ticket_id: str
    category: ComplaintCategory
    ticket_status: TicketStatus
    summary: str | None
    order_id: str
    created_at: datetime
    amount_minor: int | None
    currency: str | None
    approval_status: str | None
    refund_status: str | None
    expires_at: datetime | None
    flags: list[ReviewerFlag]


class ReviewerQueueResponse(BaseModel):
    tab: Literal["pending", "in_progress", "completed", "rejected"]
    items: list[ReviewerQueueItem]
    total: int
    limit: int
    offset: int


class ReviewerNoteResponse(BaseModel):
    id: UUID
    kind: ReviewerNoteKind
    body: str
    created_at: datetime


class ReviewerNoteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["note", "handled_manually"] = "note"
    body: str = Field(min_length=1, max_length=4000)


class ReviewEvidence(BaseModel):
    id: UUID
    kind: Literal["description", "photo"]
    original_name: str
    content_type: str
    size_bytes: int
    created_at: datetime


class ReviewMessage(BaseModel):
    sender_role: Literal["customer", "agent", "system"]
    body: str
    card_type: str | None
    card_payload: dict[str, object] | None
    created_at: datetime


class ReviewReturn(BaseModel):
    status: str
    inspection_status: str


class ApprovalReviewResponse(BaseModel):
    approval_id: UUID
    ticket_id: str
    customer_name: str
    category: ComplaintCategory
    ticket_status: TicketStatus
    order_id: str
    order_status: str
    shipment_status: str
    amount_minor: int
    currency: str
    action_type: str
    reason: str
    evidence_refs: list[str]
    policy_refs: list[str]
    missing_information: list[str]
    policy_version: str
    order_verified: bool
    returns: list[ReviewReturn]
    approval_status: str
    expires_at: datetime
    refund_status: str | None
    flags: list[ReviewerFlag]
    evidence: list[ReviewEvidence]
    messages: list[ReviewMessage]
    notes: list[ReviewerNoteResponse]
    decided_by_name: str | None = None
    decided_at: datetime | None = None


class EscalationReviewResponse(BaseModel):
    ticket_id: str
    customer_name: str
    category: ComplaintCategory
    ticket_status: TicketStatus
    summary: str | None
    order_id: str
    reason_code: ReasonCode | None
    notes: list[ReviewerNoteResponse]
    evidence: list[ReviewEvidence]
    messages: list[ReviewMessage]


class ReviewerDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ReviewerDecision
    reason: str | None = Field(default=None, max_length=4000)


class ReviewerDecisionResponse(BaseModel):
    approval_id: UUID
    decision: ReviewerDecision
    status: Literal["approved", "rejected"]
    reason: str | None


class ReviewerNoteCreateResponse(ReviewerNoteResponse):
    ticket_id: str
