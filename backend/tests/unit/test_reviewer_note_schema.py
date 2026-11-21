"""Reviewer note kinds distinguish system-written notes from human notes."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.domain.enums import ReviewerNoteKind
from app.schemas.reviewer import ReviewerNoteCreateRequest, ReviewerNoteResponse


def test_system_refund_note_kind_is_output_only() -> None:
    with pytest.raises(ValidationError):
        ReviewerNoteCreateRequest.model_validate(
            {"kind": "system_refund_confirmed", "body": "Synthetic note"}
        )

    response = ReviewerNoteResponse(
        id=uuid4(),
        kind=ReviewerNoteKind.SYSTEM_REFUND_CONFIRMED,
        body="Synthetic note",
        created_at=datetime(2026, 10, 25, 18, 20, tzinfo=UTC),
    )

    assert response.kind is ReviewerNoteKind.SYSTEM_REFUND_CONFIRMED
