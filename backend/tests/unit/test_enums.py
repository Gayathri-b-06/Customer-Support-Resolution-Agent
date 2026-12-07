"""Tests that domain enums match only PRD-defined values."""

from enum import StrEnum

from app.domain.enums import (
    ApprovalStatus,
    ComplaintCategory,
    EligibilityOutcome,
    EvidenceKind,
    InspectionStatus,
    MessageSenderRole,
    NoteKind,
    ReasonCode,
    RefundOperationStatus,
    ReturnStatus,
    ReviewerDecision,
    Role,
    RunStatus,
    TicketStatus,
)


def _values(enum_type: type[StrEnum]) -> set[str]:
    return {member.value for member in enum_type}


def test_domain_enums_match_prd_values() -> None:
    assert _values(Role) == {"customer", "reviewer"}
    assert _values(ComplaintCategory) == {"order_status", "refund_request", "damaged_item"}
    assert _values(ApprovalStatus) == {
        "pending",
        "approved",
        "rejected",
        "expired",
        "superseded",
    }
    assert _values(ReviewerDecision) == {"approve", "reject"}
    assert _values(TicketStatus) == {
        "received",
        "investigating",
        "needs_information",
        "awaiting_review",
        "processing",
        "being_checked",
        "resolved",
        "not_approved",
        "not_eligible",
        "waiting",
        "escalated",
        "failed",
    }
    assert _values(RunStatus) == {
        "accepted",
        "running",
        "waiting_for_approval",
        "waiting_for_customer_info",
        "completed",
        "failed",
        "awaiting_reconciliation",
        "escalated",
    }
    assert _values(RefundOperationStatus) == {
        "created",
        "reserved",
        "submitted",
        "processing",
        "succeeded",
        "failed",
        "unknown",
        "pending_reconciliation",
        "cancelled",
    }
    assert _values(ReturnStatus) == {"not_requested", "in_transit", "received", "unknown"}
    assert _values(InspectionStatus) == {"not_inspected", "passed", "failed", "unknown"}
    assert _values(MessageSenderRole) == {"customer", "agent", "system"}
    assert _values(EvidenceKind) == {"description", "photo"}
    assert _values(NoteKind) == {"note", "handled_manually"}
    assert _values(EligibilityOutcome) == {
        "ELIGIBLE",
        "INELIGIBLE",
        "NOT_YET_ELIGIBLE",
        "NEEDS_INFORMATION",
        "ESCALATE",
    }
    assert _values(ReasonCode) == {
        "DELIVERY_DATE_MISSING",
        "RETURN_WINDOW_EXPIRED",
        "DAMAGE_WINDOW_EXPIRED",
        "CONDITION_UNKNOWN",
        "INSPECTION_FAILED",
        "INSPECTION_PENDING",
        "RETURN_IN_TRANSIT",
        "RETURN_NOT_RECEIVED",
        "RETURN_STATUS_UNKNOWN",
        "EVIDENCE_MISSING",
        "FACTS_CONFLICT",
        "AMOUNT_EXCEEDS_BALANCE",
        "DUPLICATE_ACTIVE_REFUND",
        "POLICY_NOT_FOUND",
        "POLICY_CONFLICT",
        "ORDER_NOT_VERIFIED",
        "CONFIG_MISSING",
        "LLM_TIMEOUT",
        "EMBEDDING_UNAVAILABLE",
        "WORKFLOW_EXECUTION_FAILED",
    }
