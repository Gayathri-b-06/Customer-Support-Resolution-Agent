from __future__ import annotations

from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.domain.enums import TicketStatus
from evals.observed_mode import EvalTicketMissingError, observed_mode_for_ticket


class _OneRow:
    def __init__(self, row: tuple[str, bool, bool] | None) -> None:
        self.row = row

    def one_or_none(self) -> tuple[str, bool, bool] | None:
        return self.row


@pytest.mark.parametrize(
    ("row", "expected_mode", "expected_escalation"),
    [
        ((TicketStatus.RESOLVED.value, False, False), "fully_automated", False),
        ((TicketStatus.AWAITING_REVIEW.value, True, False), "human_assisted", False),
        ((TicketStatus.ESCALATED.value, False, True), "human_assisted", True),
        ((TicketStatus.ESCALATED.value, False, False), "fully_automated", True),
    ],
)
def test_mode_and_escalation_flag_follow_persisted_reviewer_evidence(
    row: tuple[str, bool, bool], expected_mode: str, expected_escalation: bool
) -> None:
    session = Mock()
    session.execute.return_value = _OneRow(row)

    result = observed_mode_for_ticket(session, uuid4())

    assert result.mode == expected_mode
    assert result.is_escalation is expected_escalation


def test_query_scopes_reviewer_actions_to_ticket_and_checks_reviewer_identity() -> None:
    session = Mock()
    session.execute.return_value = _OneRow((TicketStatus.RECEIVED.value, False, False))
    ticket_id = uuid4()

    observed_mode_for_ticket(session, ticket_id)

    statement: Any = session.execute.call_args.args[0]
    compiled = statement.compile()
    sql = str(compiled).lower()
    params = tuple(compiled.params.values())
    assert "approval_decided" in params
    assert "reviewer" in params
    assert ["note", "handled_manually"] in params
    assert "ticket_id" in sql
    assert ticket_id in params
    assert "users.role" in sql
    assert "approvals.reviewer_id is not null" in sql
    assert "approvals.decided_at is not null" in sql


def test_missing_scenario_ticket_is_an_error() -> None:
    session = Mock()
    session.execute.return_value = _OneRow(None)
    with pytest.raises(EvalTicketMissingError):
        observed_mode_for_ticket(session, uuid4())
