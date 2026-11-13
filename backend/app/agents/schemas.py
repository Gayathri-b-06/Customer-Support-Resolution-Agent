"""Strict model-output shapes used by the Phase 2 agents."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr


class ClassificationCategory(StrEnum):
    ORDER_STATUS = "order_status"
    REFUND_REQUEST = "refund_request"
    DAMAGED_ITEM = "damaged_item"
    UNCLEAR = "unclear"


class ClassificationConfidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ProposalAction(StrEnum):
    REQUEST_REFUND_APPROVAL = "request_refund_approval"
    ESCALATE = "escalate"


class StrictModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ClassificationOutput(StrictModelOutput):
    category: ClassificationCategory
    confidence: ClassificationConfidence
    reason: StrictStr = Field(min_length=1, max_length=240)
    mixed_issue: StrictBool


class EvidenceFact(StrictModelOutput):
    fact: StrictStr = Field(min_length=1, max_length=500)
    source_refs: tuple[StrictStr, ...]


class EvidenceSummary(StrictModelOutput):
    facts: tuple[EvidenceFact, ...]
    missing_information: tuple[StrictStr, ...]


class DraftProposal(StrictModelOutput):
    action: ProposalAction
    reason: StrictStr = Field(min_length=1, max_length=500)
    evidence_refs: tuple[StrictStr, ...]
    policy_refs: tuple[StrictStr, ...]
    missing_information: tuple[StrictStr, ...]
