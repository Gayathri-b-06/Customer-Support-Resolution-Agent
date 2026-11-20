"""Routing decisions are code-owned and follow PRD 7.8."""

from __future__ import annotations

import pytest

from app.agents.classifier import ClassificationResult
from app.agents.schemas import ClassificationCategory, ClassificationConfidence
from app.domain.enums import ComplaintCategory, EligibilityOutcome, ReasonCode
from app.workflows.nodes.classify import record_classification
from app.workflows.routing import apply_policy_retrieval_gate, route_after_rules
from app.workflows.runner import _map_final_status
from app.workflows.state import WorkflowState


@pytest.mark.parametrize(
    ("outcome", "expected"),
    (
        (EligibilityOutcome.ELIGIBLE, "draft_proposal"),
        (EligibilityOutcome.INELIGIBLE, "answer_only"),
        (EligibilityOutcome.NOT_YET_ELIGIBLE, "answer_only"),
        (EligibilityOutcome.NEEDS_INFORMATION, "ask_customer"),
        (EligibilityOutcome.ESCALATE, "escalate"),
    ),
)
def test_each_rules_outcome_uses_the_prd_route(
    outcome: EligibilityOutcome, expected: str
) -> None:
    state: WorkflowState = {
        "complaint_category": ComplaintCategory.REFUND_REQUEST,
        "eligibility_outcome": outcome,
    }
    assert route_after_rules(state) == expected


def test_order_status_routes_to_answer_after_rules_and_never_to_draft() -> None:
    state: WorkflowState = {
        "complaint_category": ComplaintCategory.ORDER_STATUS,
        "eligibility_outcome": EligibilityOutcome.INELIGIBLE,
    }
    assert route_after_rules(state) == "answer_only"


def test_eligible_outcome_without_retrieved_policy_passages_escalates() -> None:
    outcome, reason = apply_policy_retrieval_gate(EligibilityOutcome.ELIGIBLE, [])
    state: WorkflowState = {
        "complaint_category": ComplaintCategory.REFUND_REQUEST,
        "eligibility_outcome": outcome,
        "policy_references": [],
        "reason_codes": [reason.value] if reason else [],
    }

    assert outcome is EligibilityOutcome.ESCALATE
    assert reason is ReasonCode.POLICY_NOT_FOUND
    assert route_after_rules(state) == "escalate"


def test_classifier_mismatch_is_audited_without_changing_customer_category() -> None:
    selected = ComplaintCategory.REFUND_REQUEST
    classification = ClassificationResult(
        category=ClassificationCategory.ORDER_STATUS,
        confidence=ClassificationConfidence.HIGH,
        reason="The synthetic message asks about delivery.",
        mixed_issue=True,
        prompt_version="classifier.v1",
    )

    update = record_classification({"complaint_category": selected}, classification)

    assert update["complaint_category"] is selected
    assert update["classifier_category"] is ClassificationCategory.ORDER_STATUS
    assert update["classifier_mismatch"] is True
    assert update["mixed_issue"] is True
    assert update["classifier_prompt_version"] == "classifier.v1"


def test_escalated_run_preserves_code_reason_for_reviewer_queue() -> None:
    state: WorkflowState = {
        "run_status": "escalated",
        "reason_codes": [ReasonCode.POLICY_NOT_FOUND.value],
    }

    status, metrics = _map_final_status(state)

    assert status.value == "escalated"
    assert metrics == {"reason_code": ReasonCode.POLICY_NOT_FOUND.value}
