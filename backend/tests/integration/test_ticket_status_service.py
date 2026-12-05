"""Guarded PostgreSQL tests for the service-only ticket status transition path."""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models.models import (
    ActionProposal,
    Order,
    RefundOperation,
    Return,
    Ticket,
    WorkflowRun,
)
from app.domain.enums import (
    ComplaintCategory,
    RefundOperationStatus,
    RunStatus,
    TicketStatus,
)
from app.domain.state_machines import TICKET_STATUS_TRANSITIONS
from app.services import ticket_service
from app.services.ticket_service import (
    InvalidTicketStatusTransitionError,
    StaleTicketStatusError,
    TicketForStatusChangeNotFoundError,
    TicketStatusGuardError,
)
from scripts.seed_data import seed_data

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
PAST = NOW - timedelta(minutes=10)
TEST_SECRET = "P1-15-synthetic-test-secret-" + "s" * 48
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@localhost:5432/status_test"


@pytest.fixture
def seeded_status_engine(migrated_engine: Engine) -> Generator[Engine, None, None]:
    with migrated_engine.begin() as connection:
        seed_data(connection, NOW)
    yield migrated_engine


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(UNUSED_DATABASE_URL),
        test_database_url=SecretStr(UNUSED_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-evidence"),
        payment_service_url="http://localhost:8100/payments",
        shipping_service_url="http://localhost:8100/shipping",
        ticketing_service_url="http://localhost:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _ticket(session: Session, display_id: str = "TKT-102") -> Ticket:
    result = session.scalar(select(Ticket).where(Ticket.display_id == display_id))
    assert result is not None
    return result


def _return_for_ticket(session: Session, ticket: Ticket) -> Return:
    result = session.scalar(select(Return).where(Return.order_id == ticket.order_id))
    assert result is not None
    return result


def _add_operation(
    session: Session,
    ticket: Ticket,
    status: RefundOperationStatus,
    created_at: datetime = NOW,
) -> RefundOperation:
    return_row = _return_for_ticket(session, ticket)
    run = WorkflowRun(
        ticket_id=ticket.id,
        thread_id=f"p1-15-{uuid4()}",
        status=RunStatus.RUNNING.value,
        started_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(run)
    session.flush()
    proposal = ActionProposal(
        run_id=run.id,
        action_type="refund",
        payload={"synthetic": True},
        payload_hash=str(uuid4()),
        status="proposed",
        amount_minor=100,
        currency="INR",
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(proposal)
    session.flush()
    operation = RefundOperation(
        order_id=ticket.order_id,
        return_id=return_row.id,
        proposal_id=proposal.id,
        amount_minor=100,
        currency="INR",
        idempotency_key=f"p1-15-{uuid4()}",
        status=status.value,
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(operation)
    session.flush()
    return operation


ALLOWED_TRANSITIONS = tuple(
    (current, new)
    for current, destinations in TICKET_STATUS_TRANSITIONS.items()
    for new in destinations
)


@pytest.mark.parametrize(
    ("current_status", "new_status"),
    ALLOWED_TRANSITIONS,
    ids=[f"{current.value}-to-{new.value}" for current, new in ALLOWED_TRANSITIONS],
)
def test_every_allowed_transition_succeeds_with_verified_guards_and_forward_time(
    seeded_status_engine: Engine,
    current_status: TicketStatus,
    new_status: TicketStatus,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        ticket.status = current_status.value
        session.flush()
        updated_at_before_service_call = ticket.updated_at
        operation_status = {
            TicketStatus.PROCESSING: RefundOperationStatus.RESERVED,
            TicketStatus.BEING_CHECKED: RefundOperationStatus.UNKNOWN,
            TicketStatus.RESOLVED: RefundOperationStatus.SUCCEEDED,
            TicketStatus.FAILED: RefundOperationStatus.FAILED,
        }.get(new_status)
        if operation_status is not None:
            _add_operation(session, ticket, operation_status)

        changed = ticket_service.change_ticket_status(
            session, ticket.id, current_status, new_status, NOW
        )
        assert changed.status == new_status.value
        assert changed.updated_at == max(updated_at_before_service_call, NOW)


def test_every_disallowed_pair_in_the_full_matrix_raises_without_changing_the_row(
    seeded_status_engine: Engine,
) -> None:
    allowed = set(ALLOWED_TRANSITIONS)
    with Session(seeded_status_engine) as session:
        ticket = _ticket(session)
        for current_status in TicketStatus:
            for new_status in TicketStatus:
                if (current_status, new_status) in allowed:
                    continue
                ticket.status = current_status.value
                session.flush()
                with pytest.raises(InvalidTicketStatusTransitionError):
                    ticket_service.change_ticket_status(
                        session, ticket.id, current_status, new_status, NOW
                    )
                session.refresh(ticket)
                assert ticket.status == current_status.value
        session.rollback()


def test_missing_ticket_and_stale_expected_status_are_typed_and_leave_no_change(
    seeded_status_engine: Engine,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        with pytest.raises(TicketForStatusChangeNotFoundError):
            ticket_service.change_ticket_status(
                session, uuid4(), TicketStatus.RECEIVED, TicketStatus.INVESTIGATING, NOW
            )
        with pytest.raises(StaleTicketStatusError):
            ticket_service.change_ticket_status(
                session, ticket.id, TicketStatus.INVESTIGATING, TicketStatus.NEEDS_INFORMATION, NOW
            )
        assert ticket.status == TicketStatus.RECEIVED.value


def test_forward_only_timestamp_and_only_target_ticket_change(
    seeded_status_engine: Engine,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        target = _ticket(session, "TKT-102")
        other = _ticket(session, "TKT-103")
        other_values = (other.status, other.updated_at)
        target_before = target.updated_at
        later = target_before + timedelta(days=1)
        first = ticket_service.change_ticket_status(
            session, target.id, TicketStatus.RECEIVED, TicketStatus.INVESTIGATING, later
        )
        assert first.updated_at == later
        second = ticket_service.change_ticket_status(
            session,
            target.id,
            TicketStatus.INVESTIGATING,
            TicketStatus.NEEDS_INFORMATION,
            PAST,
        )
        assert second.updated_at == later
        assert (other.status, other.updated_at) == other_values


@pytest.mark.parametrize(
    ("new_status", "operation_status"),
    [
        (TicketStatus.PROCESSING, RefundOperationStatus.CREATED),
        (TicketStatus.BEING_CHECKED, RefundOperationStatus.PROCESSING),
        (TicketStatus.RESOLVED, RefundOperationStatus.PROCESSING),
    ],
)
def test_wrong_or_missing_refund_operation_fails_closed(
    seeded_status_engine: Engine,
    new_status: TicketStatus,
    operation_status: RefundOperationStatus,
) -> None:
    source = {
        TicketStatus.PROCESSING: TicketStatus.AWAITING_REVIEW,
        TicketStatus.BEING_CHECKED: TicketStatus.PROCESSING,
        TicketStatus.RESOLVED: TicketStatus.INVESTIGATING,
    }[new_status]
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        ticket.status = source.value
        session.flush()
        _add_operation(session, ticket, operation_status)
        with pytest.raises(TicketStatusGuardError):
            ticket_service.change_ticket_status(session, ticket.id, source, new_status, NOW)
        assert ticket.status == source.value


def test_failed_requires_no_active_operation_and_one_latest_failed_operation(
    seeded_status_engine: Engine,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        ticket.status = TicketStatus.PROCESSING.value
        session.flush()
        _add_operation(session, ticket, RefundOperationStatus.FAILED)
        changed = ticket_service.change_ticket_status(
            session, ticket.id, TicketStatus.PROCESSING, TicketStatus.FAILED, NOW
        )
        assert changed.status == TicketStatus.FAILED.value


@pytest.mark.parametrize("bad_history", ["active", "cancelled_latest", "latest_tie"])
def test_failed_guard_rejects_active_or_ambiguous_operation_history(
    seeded_status_engine: Engine, bad_history: str
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        ticket.status = TicketStatus.PROCESSING.value
        session.flush()
        if bad_history == "active":
            _add_operation(session, ticket, RefundOperationStatus.PROCESSING)
        elif bad_history == "cancelled_latest":
            _add_operation(session, ticket, RefundOperationStatus.FAILED, PAST)
            _add_operation(session, ticket, RefundOperationStatus.CANCELLED, NOW)
        else:
            _add_operation(session, ticket, RefundOperationStatus.FAILED, NOW)
            _add_operation(session, ticket, RefundOperationStatus.CANCELLED, NOW)
        with pytest.raises(TicketStatusGuardError):
            ticket_service.change_ticket_status(
                session, ticket.id, TicketStatus.PROCESSING, TicketStatus.FAILED, NOW
            )
        assert ticket.status == TicketStatus.PROCESSING.value


def test_several_historical_operations_are_allowed_when_one_is_active(
    seeded_status_engine: Engine,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        ticket.status = TicketStatus.AWAITING_REVIEW.value
        session.flush()
        _add_operation(session, ticket, RefundOperationStatus.FAILED, PAST)
        _add_operation(session, ticket, RefundOperationStatus.PROCESSING, NOW)
        changed = ticket_service.change_ticket_status(
            session, ticket.id, TicketStatus.AWAITING_REVIEW, TicketStatus.PROCESSING, NOW
        )
        assert changed.status == TicketStatus.PROCESSING.value


@pytest.mark.parametrize("return_count", [0, 2])
def test_refund_guard_rejects_missing_or_multiple_return_rows(
    seeded_status_engine: Engine, return_count: int
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        if return_count == 0:
            # ORD115 has no return row; make its seeded order-status ticket a refund ticket.
            ticket = _ticket(session, "TKT-115")
            ticket.category = ComplaintCategory.REFUND_REQUEST.value
            ticket.status = TicketStatus.AWAITING_REVIEW.value
        else:
            order = session.get(Order, ticket.order_id)
            assert order is not None
            session.add(
                Return(
                    order_id=order.id,
                    status="received",
                    inspection_status="passed",
                    requested_at=NOW,
                    received_at=NOW,
                    created_at=NOW,
                    updated_at=NOW,
                )
            )
            ticket.status = TicketStatus.AWAITING_REVIEW.value
            session.flush()
        with pytest.raises(TicketStatusGuardError):
            ticket_service.change_ticket_status(
                session, ticket.id, TicketStatus.AWAITING_REVIEW, TicketStatus.PROCESSING, NOW
            )
        assert ticket.status == TicketStatus.AWAITING_REVIEW.value


@pytest.mark.parametrize(
    ("current_status", "new_status", "operation_status"),
    [
        (TicketStatus.INVESTIGATING, TicketStatus.RESOLVED, RefundOperationStatus.SUCCEEDED),
        (TicketStatus.AWAITING_REVIEW, TicketStatus.PROCESSING, RefundOperationStatus.RESERVED),
        (TicketStatus.PROCESSING, TicketStatus.BEING_CHECKED, RefundOperationStatus.UNKNOWN),
        (TicketStatus.PROCESSING, TicketStatus.FAILED, RefundOperationStatus.FAILED),
    ],
)
def test_refund_guard_accepts_verified_operation_for_each_guarded_status(
    seeded_status_engine: Engine,
    current_status: TicketStatus,
    new_status: TicketStatus,
    operation_status: RefundOperationStatus,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        ticket.status = current_status.value
        session.flush()
        _add_operation(session, ticket, operation_status)
        changed = ticket_service.change_ticket_status(
            session, ticket.id, current_status, new_status, NOW
        )
        assert changed.status == new_status.value


@pytest.mark.parametrize(
    ("new_status", "operation_status"),
    [
        (TicketStatus.PROCESSING, RefundOperationStatus.RESERVED),
        (TicketStatus.PROCESSING, RefundOperationStatus.SUBMITTED),
        (TicketStatus.PROCESSING, RefundOperationStatus.PROCESSING),
        (TicketStatus.BEING_CHECKED, RefundOperationStatus.UNKNOWN),
        (TicketStatus.BEING_CHECKED, RefundOperationStatus.PENDING_RECONCILIATION),
        (TicketStatus.RESOLVED, RefundOperationStatus.SUCCEEDED),
    ],
)
def test_each_allowed_active_operation_state_passes_its_guard(
    seeded_status_engine: Engine,
    new_status: TicketStatus,
    operation_status: RefundOperationStatus,
) -> None:
    source = {
        TicketStatus.PROCESSING: TicketStatus.AWAITING_REVIEW,
        TicketStatus.BEING_CHECKED: TicketStatus.PROCESSING,
        TicketStatus.RESOLVED: TicketStatus.INVESTIGATING,
    }[new_status]
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session)
        ticket.status = source.value
        session.flush()
        _add_operation(session, ticket, operation_status)
        changed = ticket_service.change_ticket_status(
            session, ticket.id, source, new_status, NOW
        )
        assert changed.status == new_status.value


def test_order_status_ticket_requires_saved_answer_flag_and_forbids_refund_states(
    seeded_status_engine: Engine,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session, "TKT-113")
        ticket.status = TicketStatus.INVESTIGATING.value
        session.flush()
        with pytest.raises(TicketStatusGuardError):
            ticket_service.change_ticket_status(
                session, ticket.id, TicketStatus.INVESTIGATING, TicketStatus.RESOLVED, NOW
            )
        assert ticket.status == TicketStatus.INVESTIGATING.value
        resolved = ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.INVESTIGATING,
            TicketStatus.RESOLVED,
            NOW,
            verified_answer_delivered=True,
        )
        assert resolved.status == TicketStatus.RESOLVED.value


@pytest.mark.parametrize(
    ("current_status", "new_status"),
    [
        (TicketStatus.INVESTIGATING, TicketStatus.AWAITING_REVIEW),
        (TicketStatus.AWAITING_REVIEW, TicketStatus.PROCESSING),
        (TicketStatus.PROCESSING, TicketStatus.BEING_CHECKED),
        (TicketStatus.AWAITING_REVIEW, TicketStatus.NOT_APPROVED),
        (TicketStatus.INVESTIGATING, TicketStatus.NOT_ELIGIBLE),
        (TicketStatus.INVESTIGATING, TicketStatus.WAITING),
        (TicketStatus.PROCESSING, TicketStatus.FAILED),
    ],
)
def test_order_status_ticket_forbids_waiting_and_all_refund_statuses(
    seeded_status_engine: Engine,
    current_status: TicketStatus,
    new_status: TicketStatus,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session, "TKT-113")
        ticket.status = current_status.value
        session.flush()
        with pytest.raises(TicketStatusGuardError):
            ticket_service.change_ticket_status(
                session, ticket.id, current_status, new_status, NOW
            )
        assert ticket.status == current_status.value


def test_order_status_information_and_escalation_transitions_remain_available(
    seeded_status_engine: Engine,
) -> None:
    with Session(seeded_status_engine) as session, session.begin():
        ticket = _ticket(session, "TKT-113")
        ticket.status = TicketStatus.INVESTIGATING.value
        session.flush()
        changed = ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.INVESTIGATING,
            TicketStatus.NEEDS_INFORMATION,
            NOW,
        )
        assert changed.status == TicketStatus.NEEDS_INFORMATION.value
        changed = ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.NEEDS_INFORMATION,
            TicketStatus.INVESTIGATING,
            NOW,
        )
        changed = ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.INVESTIGATING,
            TicketStatus.ESCALATED,
            NOW,
        )
        assert changed.status == TicketStatus.ESCALATED.value


def test_two_concurrent_changes_have_exactly_one_winner(seeded_status_engine: Engine) -> None:
    with Session(seeded_status_engine) as session:
        ticket_id = _ticket(session).id
        session.rollback()
    barrier = Barrier(2)

    def attempt_change() -> str:
        with Session(seeded_status_engine) as session:
            barrier.wait(timeout=10)
            try:
                with session.begin():
                    ticket_service.change_ticket_status(
                        session,
                        ticket_id,
                        TicketStatus.RECEIVED,
                        TicketStatus.INVESTIGATING,
                        NOW,
                    )
                return "won"
            except StaleTicketStatusError:
                return "stale"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _index: attempt_change(), range(2)))
    assert sorted(outcomes) == ["stale", "won"]
    with Session(seeded_status_engine) as session:
        assert _ticket(session).status == TicketStatus.INVESTIGATING.value
