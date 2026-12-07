"""Domain values defined explicitly by the product requirements."""

from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    REVIEWER = "reviewer"


class ComplaintCategory(StrEnum):
    ORDER_STATUS = "order_status"
    REFUND_REQUEST = "refund_request"
    DAMAGED_ITEM = "damaged_item"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"


class ReviewerDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class TicketStatus(StrEnum):
    RECEIVED = "received"
    INVESTIGATING = "investigating"
    NEEDS_INFORMATION = "needs_information"
    AWAITING_REVIEW = "awaiting_review"
    PROCESSING = "processing"
    BEING_CHECKED = "being_checked"
    RESOLVED = "resolved"
    NOT_APPROVED = "not_approved"
    NOT_ELIGIBLE = "not_eligible"
    WAITING = "waiting"
    ESCALATED = "escalated"
    FAILED = "failed"


class RunStatus(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    WAITING_FOR_CUSTOMER_INFO = "waiting_for_customer_info"
    COMPLETED = "completed"
    FAILED = "failed"
    AWAITING_RECONCILIATION = "awaiting_reconciliation"
    ESCALATED = "escalated"


class RefundOperationStatus(StrEnum):
    CREATED = "created"
    RESERVED = "reserved"
    SUBMITTED = "submitted"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"
    PENDING_RECONCILIATION = "pending_reconciliation"
    CANCELLED = "cancelled"


class ReturnStatus(StrEnum):
    NOT_REQUESTED = "not_requested"
    IN_TRANSIT = "in_transit"
    RECEIVED = "received"
    UNKNOWN = "unknown"


class InspectionStatus(StrEnum):
    NOT_INSPECTED = "not_inspected"
    PASSED = "passed"
    FAILED = "failed"
    UNKNOWN = "unknown"


class MessageSenderRole(StrEnum):
    CUSTOMER = "customer"
    AGENT = "agent"
    SYSTEM = "system"


class EvidenceKind(StrEnum):
    DESCRIPTION = "description"
    PHOTO = "photo"


class NoteKind(StrEnum):
    NOTE = "note"
    HANDLED_MANUALLY = "handled_manually"


class ReviewerNoteKind(StrEnum):
    NOTE = "note"
    HANDLED_MANUALLY = "handled_manually"
    SYSTEM_REFUND_CONFIRMED = "system_refund_confirmed"


class EligibilityOutcome(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"
    NOT_YET_ELIGIBLE = "NOT_YET_ELIGIBLE"
    NEEDS_INFORMATION = "NEEDS_INFORMATION"
    ESCALATE = "ESCALATE"


class ReasonCode(StrEnum):
    DELIVERY_DATE_MISSING = "DELIVERY_DATE_MISSING"
    RETURN_WINDOW_EXPIRED = "RETURN_WINDOW_EXPIRED"
    DAMAGE_WINDOW_EXPIRED = "DAMAGE_WINDOW_EXPIRED"
    CONDITION_UNKNOWN = "CONDITION_UNKNOWN"
    INSPECTION_FAILED = "INSPECTION_FAILED"
    INSPECTION_PENDING = "INSPECTION_PENDING"
    RETURN_IN_TRANSIT = "RETURN_IN_TRANSIT"
    RETURN_NOT_RECEIVED = "RETURN_NOT_RECEIVED"
    RETURN_STATUS_UNKNOWN = "RETURN_STATUS_UNKNOWN"
    EVIDENCE_MISSING = "EVIDENCE_MISSING"
    FACTS_CONFLICT = "FACTS_CONFLICT"
    AMOUNT_EXCEEDS_BALANCE = "AMOUNT_EXCEEDS_BALANCE"
    DUPLICATE_ACTIVE_REFUND = "DUPLICATE_ACTIVE_REFUND"
    POLICY_NOT_FOUND = "POLICY_NOT_FOUND"
    POLICY_CONFLICT = "POLICY_CONFLICT"
    ORDER_NOT_VERIFIED = "ORDER_NOT_VERIFIED"
    CONFIG_MISSING = "CONFIG_MISSING"
    LLM_TIMEOUT = "LLM_TIMEOUT"
    EMBEDDING_UNAVAILABLE = "EMBEDDING_UNAVAILABLE"
    WORKFLOW_EXECUTION_FAILED = "WORKFLOW_EXECUTION_FAILED"
