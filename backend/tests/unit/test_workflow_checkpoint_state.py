"""Focused checks for enum values restored from persisted workflow checkpoints."""

from __future__ import annotations

import pytest

from app.domain.enums import ComplaintCategory
from app.workflows.graph import WorkflowCheckpointStateError
from app.workflows.production import _restored_complaint_category


def test_restored_complaint_category_converts_saved_value_to_enum() -> None:
    category = _restored_complaint_category({"complaint_category": "damaged_item"})

    assert category is ComplaintCategory.DAMAGED_ITEM


@pytest.mark.parametrize(
    "checkpoint_values",
    [
        {},
        {"complaint_category": "unrecognized"},
        {"complaint_category": None},
    ],
)
def test_invalid_restored_category_raises_typed_error_without_value(
    checkpoint_values: dict[str, object],
) -> None:
    with pytest.raises(WorkflowCheckpointStateError) as raised:
        _restored_complaint_category(checkpoint_values)

    assert raised.value.reason_code == "WORKFLOW_CHECKPOINT_STATE_INVALID"
    assert str(raised.value) == ""
