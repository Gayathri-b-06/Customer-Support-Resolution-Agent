"""The agent output contracts are strict, closed and contain no computed money."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.agents.schemas import (
    ClassificationCategory,
    ClassificationConfidence,
    ClassificationOutput,
    DraftProposal,
    EvidenceSummary,
    ProposalAction,
)


def test_classification_uses_closed_category_and_confidence_enums() -> None:
    assert {item.value for item in ClassificationCategory} == {
        "order_status",
        "refund_request",
        "damaged_item",
        "unclear",
    }
    assert {item.value for item in ClassificationConfidence} == {"low", "medium", "high"}
    parsed = ClassificationOutput.model_validate_json(
        json.dumps(
            {
                "category": "unclear",
                "confidence": "low",
                "reason": "Synthetic message",
                "mixed_issue": False,
            }
        )
    )
    assert parsed.category is ClassificationCategory.UNCLEAR


def test_draft_proposal_uses_action_enum_and_has_no_amount_field() -> None:
    assert {item.value for item in ProposalAction} == {
        "request_refund_approval",
        "escalate",
    }
    proposal = DraftProposal.model_validate_json(
        json.dumps(
            {
                "action": "request_refund_approval",
                "reason": "Synthetic verified facts",
                "evidence_refs": ["RET102"],
                "policy_refs": ["refund-v1:3"],
                "missing_information": [],
            }
        )
    )
    assert proposal.action is ProposalAction.REQUEST_REFUND_APPROVAL
    assert "amount_minor" not in DraftProposal.model_fields

    with pytest.raises(ValidationError):
        DraftProposal.model_validate_json(
            json.dumps(
                {
                    "action": "refund_whatever",
                    "reason": "Synthetic",
                    "evidence_refs": [],
                    "policy_refs": [],
                    "missing_information": [],
                    "amount_minor": 249900,
                }
            )
        )


def test_evidence_summary_requires_source_references() -> None:
    summary = EvidenceSummary.model_validate_json(
        json.dumps(
            {
                "facts": [
                    {"fact": "Delivered on a verified date", "source_refs": ["ORD102"]}
                ],
                "missing_information": [],
            }
        )
    )
    assert summary.facts[0].source_refs == ("ORD102",)
    with pytest.raises(ValidationError):
        EvidenceSummary.model_validate_json(
            json.dumps(
                {"facts": [{"fact": "Unreferenced claim"}], "missing_information": []}
            )
        )
