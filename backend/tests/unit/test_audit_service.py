"""Unit checks for audit redaction, labels, and row-lock order."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import pytest

from app.db.models.models import WorkflowRun
from app.services import audit_service


@pytest.mark.parametrize(
    "event_type",
    (
        "approval_decided",
        "proposal_saved",
        "classification_completed",
        "tool_completed",
    ),
)
def test_new_audit_writers_use_the_full_lock_order(
    monkeypatch: pytest.MonkeyPatch, event_type: str
) -> None:
    run_id, ticket_id, order_id, proposal_id, operation_id = (uuid4() for _ in range(5))
    run = SimpleNamespace(id=run_id, ticket_id=ticket_id)
    ticket = SimpleNamespace(id=ticket_id, order_id=order_id)
    order = SimpleNamespace(id=order_id)
    proposal = SimpleNamespace(id=proposal_id, run_id=run_id)
    operation = SimpleNamespace(id=operation_id, proposal_id=proposal_id)
    candidate_rows = iter((run, ticket, proposal, operation, operation))
    lock_order: list[str] = []

    class SessionStub:
        def scalar(self, _statement: object) -> object:
            return next(candidate_rows)

        def add(self, _event: object) -> None:
            return None

        def flush(self) -> None:
            return None

    session = SessionStub()

    def record(name: str, value: object) -> Callable[..., object]:
        def get(*_args: object, **_kwargs: object) -> object:
            lock_order.append(name)
            return value

        return get

    from app.db.repositories import approval_repository

    monkeypatch.setattr(approval_repository, "get_order", record("Order", order))
    monkeypatch.setattr(approval_repository, "get_ticket", record("Ticket", ticket))
    monkeypatch.setattr(approval_repository, "get_run", record("Run", run))
    monkeypatch.setattr(approval_repository, "get_proposal", record("Proposal", proposal))
    original_scalar = session.scalar
    scalar_calls = 0

    def scalar_with_operation_lock(statement: object) -> object:
        nonlocal scalar_calls
        scalar_calls += 1
        if scalar_calls == 5:
            lock_order.append("RefundOperation")
            return operation
        return original_scalar(statement)

    monkeypatch.setattr(session, "scalar", scalar_with_operation_lock)
    payloads: dict[str, dict[str, object]] = {
        "approval_decided": {"decision": "approve", "status": "approved"},
        "proposal_saved": {"status": "pending"},
        "classification_completed": {
            "category": "refund_request",
            "confidence": "high",
            "mismatch": False,
            "mixed_issue": False,
            "prompt_version": "classifier_v1",
        },
        "tool_completed": {"tool": "get_order", "success": True},
    }
    audit_service.add_event(
        session,  # type: ignore[arg-type]
        run_id=run_id,
        event_type=event_type,
        actor="test",
        payload={**payloads[event_type], "customer_text": "must be dropped"},
        created_at=datetime(2026, 11, 22, tzinfo=UTC),
    )
    assert lock_order == ["Order", "Ticket", "Run", "Proposal", "RefundOperation"]


def test_a_run_without_a_ticket_link_locks_only_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.db.repositories import approval_repository

    run = SimpleNamespace(id=uuid4(), ticket_id=uuid4())
    calls: list[str] = []
    scalar_values = iter((run, None))

    class SessionStub:
        def scalar(self, _statement: object) -> object:
            return next(scalar_values)

        def add(self, _event: object) -> None:
            return None

        def flush(self) -> None:
            return None

    def lock_run(*_args: object, **_kwargs: object) -> WorkflowRun:
        calls.append("Run")
        return cast(WorkflowRun, run)

    monkeypatch.setattr(approval_repository, "get_run", lock_run)
    context = audit_service.lock_run_context(SessionStub(), run.id)  # type: ignore[arg-type]
    assert context is not None
    assert context.order is None and context.ticket is None
    assert calls == ["Run"]


def test_unknown_old_event_type_gets_generic_label_and_drops_legacy_payload() -> None:
    from app.services.audit_service import AuditTimelineItem, _redact_existing_payload

    assert audit_service.GENERIC_EVENT_LABEL == "Activity recorded"
    assert _redact_existing_payload(
        "old_event_from_before_phase3",
        {"legacy_private_text": "synthetic untrusted text"},
    ) == {}
    item = AuditTimelineItem(
        uuid4(),
        audit_service.GENERIC_EVENT_LABEL,
        datetime(2026, 11, 22, tzinfo=UTC),
        {},
    )
    assert item.label == "Activity recorded"
