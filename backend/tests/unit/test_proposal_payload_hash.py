"""Deterministic proposal payload hash checks."""

from copy import deepcopy

import pytest

from app.services.proposal_service import proposal_payload_hash

BASE_PAYLOAD: dict[str, object] = {
    "action_type": "request_refund_approval",
    "amount_minor": 249900,
    "currency": "INR",
    "evidence_refs": ["evidence-1"],
    "missing_information": [],
    "order_id": "ORD102",
    "policy_refs": ["refund-eligibility:v1:7.8"],
    "policy_version": "v1",
    "reason": "The verified rules allow a refund proposal.",
}


def test_same_payload_has_same_hash_independent_of_mapping_order() -> None:
    reordered = dict(reversed(tuple(BASE_PAYLOAD.items())))
    assert proposal_payload_hash(BASE_PAYLOAD) == proposal_payload_hash(reordered)


@pytest.mark.parametrize(
    ("field", "changed"),
    [
        ("action_type", "escalate"),
        ("amount_minor", 100),
        ("currency", "USD"),
        ("evidence_refs", ["evidence-2"]),
        ("missing_information", ["photo"]),
        ("order_id", "ORD103"),
        ("policy_refs", ["refund-eligibility:v1:7.9"]),
        ("policy_version", "v2"),
        ("reason", "A different verified reason."),
    ],
)
def test_each_material_field_changes_hash(field: str, changed: object) -> None:
    payload = deepcopy(BASE_PAYLOAD)
    payload[field] = changed
    assert proposal_payload_hash(payload) != proposal_payload_hash(BASE_PAYLOAD)
