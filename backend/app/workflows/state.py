"""Typed state shared by one LangGraph workflow run."""

from __future__ import annotations

from typing import TypedDict

from app.agents.schemas import ClassificationCategory, ClassificationConfidence
from app.domain.enums import ComplaintCategory, EligibilityOutcome


class WorkflowState(TypedDict, total=False):
    """Only code-owned, non-secret run facts are persisted in checkpoints."""

    run_id: str
    authenticated_user_id: str
    customer_id: str
    ticket_id: str
    order_id: str
    policy_date: str
    ticket_display_id: str
    customer_message: str
    complaint_category: ComplaintCategory
    classifier_category: ClassificationCategory
    classifier_confidence: ClassificationConfidence
    classifier_reason: str
    classifier_prompt_version: str
    classifier_mismatch: bool
    mixed_issue: bool
    verified_facts: dict[str, object]
    policy_references: list[dict[str, object]]
    keyword_only: bool
    evidence_references: list[str]
    missing_information: list[str]
    eligibility_outcome: EligibilityOutcome
    reason_codes: list[str]
    computed_amount_paise: int
    proposed_action_id: str
    approval_id: str
    approval_resume_id: str
    execution_status: str
    external_result_reference: str
    retry_counts: dict[str, int]
    error_details: dict[str, object]
    final_response: str
    step_count: int
    model_call_count: int
    pending_question: str
    customer_reply: str
    proposal_draft: dict[str, object]
    run_status: str
