"""Guarded PostgreSQL tests for approved refund execution."""

from __future__ import annotations

from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event, Lock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from app.clients.errors import PaymentLookupNotFoundError, PaymentLookupUnavailableError
from app.clients.models import RefundResult, RefundStatus
from app.db.models.models import (
    ActionProposal,
    Approval,
    AuditEvent,
    Customer,
    Order,
    PolicyChunk,
    PolicyDocument,
    RefundOperation,
    Return,
    Ticket,
    User,
    WorkflowRun,
)
from app.db.repositories import eligibility_repository, refund_repository
from app.domain.clock import FixedClock
from app.domain.enums import (
    ComplaintCategory,
    RefundOperationStatus,
    RunStatus,
    TicketStatus,
)
from app.services.eligibility import evaluate_eligibility
from app.services.eligibility_loader import LoadedEligibilityInput, load_eligibility_input
from app.services.policy_params import select_primary_policy
from app.services.proposal_service import proposal_payload_hash
from scripts.ingest_policies import ingest_policies_with_embeddings
from scripts.seed_data import seed_data
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration
NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)


class PaymentStub:
    def __init__(self, mode: str = "normal") -> None:
        self.mode = mode
        self.started = Event()
        self.release = Event()
        self.wait_on_call = False
        self.before_call: Callable[[str, int], None] | None = None
        self.calls: list[tuple[str, int]] = []

    def create_refund(
        self,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> RefundResult:
        self.calls.append((idempotency_key, amount_minor))
        if self.before_call is not None:
            self.before_call(idempotency_key, amount_minor)
        self.started.set()
        if self.wait_on_call:
            assert self.release.wait(timeout=5)
        if self.mode == "fail":
            return RefundResult(
                provider_reference="mock-rejected",
                status=RefundStatus.REJECTED,
                amount_minor=amount_minor,
                currency="INR",
            )
        if self.mode == "timeout_after_accept":
            from app.clients.errors import PaymentOutcomeUnknownError

            raise PaymentOutcomeUnknownError
        status = RefundStatus.ACCEPTED if self.mode == "accept_pending" else RefundStatus.CONFIRMED
        return RefundResult(
            provider_reference="mock-accepted"
            if status is RefundStatus.ACCEPTED
            else "mock-confirmed",
            status=status,
            amount_minor=amount_minor,
            currency="INR",
        )

    def get_refund_by_key(self, _idempotency_key: str) -> RefundResult:
        raise PaymentLookupNotFoundError


class LookupStub:
    def __init__(
        self,
        result: RefundResult | None = None,
        error: Exception | None = None,
        *,
        retry_result: RefundResult | None = None,
        retry_error: Exception | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.retry_result = retry_result
        self.retry_error = retry_error
        self.lookup_keys: list[str] = []
        self.create_calls: list[tuple[str, int]] = []
        self.lock = Lock()
        self.lookup_count = 0

    def get_refund_by_key(self, key: str) -> RefundResult:
        with self.lock:
            self.lookup_keys.append(key)
            self.lookup_count += 1
        if self.error is not None:
            raise self.error
        if self.result is None:
            raise PaymentLookupNotFoundError
        return self.result

    def create_refund(
        self,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> RefundResult:
        del order_reference, return_reference, currency
        self.create_calls.append((idempotency_key, amount_minor))
        if self.retry_error is not None:
            raise self.retry_error
        if self.retry_result is None:
            raise PaymentLookupUnavailableError
        return self.retry_result


class TimeoutAfterAcceptProvider:
    def __init__(self) -> None:
        self.records: dict[str, RefundResult] = {}
        self.create_calls: list[tuple[str, int]] = []
        self.lookup_calls: list[str] = []

    def create_refund(
        self,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> RefundResult:
        del order_reference, return_reference
        self.create_calls.append((idempotency_key, amount_minor))
        result = RefundResult(
            provider_reference="mock-accepted-once",
            status=RefundStatus.ACCEPTED,
            amount_minor=amount_minor,
            currency="INR",
        )
        self.records[idempotency_key] = result
        from app.clients.errors import PaymentOutcomeUnknownError

        raise PaymentOutcomeUnknownError

    def get_refund_by_key(self, idempotency_key: str) -> RefundResult:
        self.lookup_calls.append(idempotency_key)
        if idempotency_key not in self.records:
            raise PaymentLookupNotFoundError
        return self.records[idempotency_key]

@pytest.fixture(scope="module")
def refund_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    ingest_policies_with_embeddings(migration_control.engine, None)
    yield migration_control
    migration_control.downgrade()


@pytest.fixture(autouse=True)
def _clear_execution_rows(refund_database: MigrationControl) -> Generator[None, None, None]:
    yield
    with Session(refund_database.engine) as session, session.begin():
        session.query(RefundOperation).delete()
        session.query(AuditEvent).filter(AuditEvent.event_type == "refund_provider_result").delete()


def _approved_case(engine: Engine) -> tuple[UUID, UUID, UUID, UUID, UUID]:
    run_id, ticket_id = uuid4(), uuid4()
    with Session(engine) as session, session.begin():
        owner = session.scalar(select(User).where(User.email == "ananya.customer@example.test"))
        reviewer = session.scalar(select(User).where(User.email == "reena.reviewer@example.test"))
        customer = (
            session.scalar(select(Customer).where(Customer.user_id == owner.id)) if owner else None
        )
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert (
            owner is not None
            and reviewer is not None
            and customer is not None
            and order is not None
        )
        ticket = Ticket(
            id=ticket_id,
            display_id=f"TKT-P34-{uuid4().hex}",
            customer_id=customer.id,
            order_id=order.id,
            category=ComplaintCategory.REFUND_REQUEST.value,
            status=TicketStatus.AWAITING_REVIEW.value,
            summary="Synthetic approved refund",
            created_at=NOW,
            updated_at=NOW,
        )
        run = WorkflowRun(
            id=run_id,
            ticket_id=ticket_id,
            thread_id=str(run_id),
            status=RunStatus.RUNNING.value,
            metrics={},
            started_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add_all([ticket, run])
        session.flush()
        order_id, reviewer_id = order.id, reviewer.id

    with Session(engine) as session, session.begin():
        verified_ticket = session.get(Ticket, ticket_id)
        order = session.get(Order, order_id)
        assert verified_ticket is not None and order is not None
        policy = select_primary_policy(
            ComplaintCategory(verified_ticket.category),
            order.purchased_at,
            eligibility_repository.list_policy_versions(session),
        ).policy
        assert policy is not None
        doc = session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.document_key == policy.document_key,
                PolicyDocument.version == policy.version,
            )
        )
        assert doc is not None
        chunk = session.scalar(
            select(PolicyChunk).where(PolicyChunk.document_id == doc.id).limit(1)
        )
        assert chunk is not None
        payload = {
            "order_id": str(order.id),
            "policy_version": policy.version,
            "amount_minor": 249900,
            "currency": "INR",
            "action_type": "request_refund_approval",
            "reason": "Synthetic eligible case",
            "evidence_refs": [],
            "policy_refs": [f"{doc.document_key}:{doc.version}:{chunk.section_ref}"],
        }
        proposal = ActionProposal(
            run_id=run_id,
            action_type="request_refund_approval",
            status="approved",
            payload=payload,
            payload_hash=proposal_payload_hash(payload),
            amount_minor=249900,
            currency="INR",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(proposal)
        session.flush()
        approval = Approval(
            proposal_id=proposal.id,
            status="approved",
            decision="approve",
            reviewer_id=reviewer_id,
            decided_at=NOW,
            expires_at=NOW.replace(year=2027),
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(approval)
        session.flush()
        approval_id, proposal_id, return_id = (
            approval.id,
            proposal.id,
            session.scalar(select(Return.id).where(Return.order_id == order_id)),
        )
        assert return_id is not None
    return approval_id, proposal_id, run_id, ticket_id, return_id


def test_p34_execution_service_exists_and_uses_stable_operation_key(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    approval_id, proposal_id, _run_id, _ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    with Session(refund_database.engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id.like("TKT-P34-%")))
        assert ticket is not None
        loaded = load_eligibility_input(session, ticket.display_id, ticket.customer_id)
        assert isinstance(loaded, LoadedEligibilityInput)
        outcome = evaluate_eligibility(loaded.facts, loaded.policies, now=NOW)
        assert outcome.outcome.value == "ELIGIBLE", outcome
    provider = PaymentStub()
    with Session(refund_database.engine) as session:
        result = refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert result.operation.proposal_id == proposal_id
    assert result.operation.idempotency_key == f"proposal:{proposal_id}"


def _insert_operation(
    engine: Engine,
    proposal_id: UUID,
    ticket_id: UUID,
    status: RefundOperationStatus,
) -> UUID:
    with Session(engine) as session, session.begin():
        ticket = session.get(Ticket, ticket_id)
        proposal = session.get(ActionProposal, proposal_id)
        assert ticket is not None and proposal is not None
        order = session.get(Order, ticket.order_id)
        assert order is not None
        returned = session.scalar(select(Return).where(Return.order_id == order.id))
        assert returned is not None
        operation = RefundOperation(
            order_id=order.id,
            return_id=returned.id,
            proposal_id=proposal_id,
            amount_minor=proposal.amount_minor,
            currency=proposal.currency,
            idempotency_key=f"proposal:{proposal_id}",
            status=status.value,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(operation)
        session.flush()
        session.execute(
            update(Ticket)
            .where(Ticket.id == ticket_id)
            .values(status=TicketStatus.PROCESSING.value)
        )
        return operation.id


def _set_reconciliation_age(
    engine: Engine,
    operation_id: UUID,
    started_at: datetime,
    *,
    provider_reference: str | None = None,
) -> None:
    with Session(engine) as session, session.begin():
        operation = session.get(RefundOperation, operation_id)
        assert operation is not None
        operation.reconciliation_started_at = started_at
        operation.provider_reference = provider_reference
        operation.updated_at = started_at


def _result(
    status: RefundStatus,
    *,
    amount_minor: int = 249900,
    provider_reference: str = "mock-confirmed",
) -> RefundResult:
    return RefundResult(
        provider_reference=provider_reference,
        status=status,
        amount_minor=amount_minor,
        currency="INR",
    )


@pytest.mark.parametrize(
    ("mode", "expected_operation", "expected_ticket", "expected_run"),
    [
        ("normal", RefundOperationStatus.SUCCEEDED, TicketStatus.RESOLVED, RunStatus.COMPLETED),
        (
            "accept_pending",
            RefundOperationStatus.PROCESSING,
            TicketStatus.PROCESSING,
            RunStatus.RUNNING,
        ),
        ("fail", RefundOperationStatus.FAILED, TicketStatus.FAILED, RunStatus.FAILED),
        (
            "timeout_after_accept",
            RefundOperationStatus.PENDING_RECONCILIATION,
            TicketStatus.BEING_CHECKED,
            RunStatus.AWAITING_RECONCILIATION,
        ),
    ],
)
def test_provider_modes_persist_safe_states_and_fixed_customer_wording(
    refund_database: MigrationControl,
    mode: str,
    expected_operation: RefundOperationStatus,
    expected_ticket: TicketStatus,
    expected_run: RunStatus,
) -> None:
    from app.services import refund_service, ticket_service

    approval_id, _proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    provider = PaymentStub(mode)
    with Session(refund_database.engine) as session:
        result = refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        status_text = ticket_service.status_text_for_ticket(session, ticket)
    assert result.operation.status == expected_operation.value
    assert result.run_status is expected_run
    assert result.provider_called is True
    assert len(provider.calls) == 1
    assert ticket.status == expected_ticket.value
    assert provider.calls == [(f"proposal:{_proposal_id}", 249900)]
    with Session(refund_database.engine) as session:
        events = tuple(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "refund_provider_result",
                )
            )
        )
    assert len(events) == 1
    assert events[0].redacted_payload == {"status": expected_operation.value}
    if expected_ticket is TicketStatus.RESOLVED:
        assert status_text == "Your refund of ₹2,499 was confirmed by the payment service."
    elif expected_ticket is TicketStatus.FAILED:
        assert status_text == "We couldn't complete your refund. A specialist will follow up."
    elif expected_ticket is TicketStatus.PROCESSING:
        assert (
            status_text
            == "The payment service accepted your refund request. Processing is still pending."
        )


def test_reserved_replay_dispatches_once_with_original_idempotency_key(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.RESERVED
    )
    provider = PaymentStub()
    with Session(refund_database.engine) as session:
        result = refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert result.provider_called is True
    assert provider.calls == [(f"proposal:{proposal_id}", 249900)]
    assert result.operation.idempotency_key == f"proposal:{proposal_id}"


def test_reservation_is_committed_before_provider_call(refund_database: MigrationControl) -> None:
    from app.services import refund_service

    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    observed: list[tuple[str, str, str]] = []

    def inspect_committed_state(idempotency_key: str, amount_minor: int) -> None:
        assert idempotency_key == f"proposal:{proposal_id}"
        assert amount_minor == 249900
        with Session(refund_database.engine) as observer:
            operation = refund_repository.for_proposal(observer, proposal_id)
            ticket = observer.get(Ticket, ticket_id)
            assert operation is not None and ticket is not None
            observed.append((operation.status, ticket.status, idempotency_key))

    provider = PaymentStub()
    provider.before_call = inspect_committed_state
    with Session(refund_database.engine) as session:
        refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert observed == [
        (
            RefundOperationStatus.SUBMITTED.value,
            TicketStatus.PROCESSING.value,
            f"proposal:{proposal_id}",
        )
    ]


def test_submitted_replay_is_left_for_p35_and_never_calls_provider(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.SUBMITTED
    )
    provider = PaymentStub()
    with Session(refund_database.engine) as session:
        result = refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert result.operation.status == RefundOperationStatus.SUBMITTED.value
    assert result.provider_called is False
    assert provider.calls == []


def test_processing_operation_reconciles_to_succeeded(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.PROCESSING
    )
    with Session(refund_database.engine) as session, session.begin():
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        run.status = RunStatus.AWAITING_RECONCILIATION.value
    provider = LookupStub(_result(RefundStatus.CONFIRMED))

    with Session(refund_database.engine) as session:
        result = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)

    assert result.operation is not None
    assert result.operation.status == RefundOperationStatus.SUCCEEDED.value
    assert provider.lookup_keys == [f"proposal:{proposal_id}"]
    assert provider.create_calls == []
    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
    assert ticket is not None and ticket.status == TicketStatus.RESOLVED.value
    assert run is not None and run.status == RunStatus.COMPLETED.value


def test_reconciled_failure_releases_the_reserved_balance(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    _approval, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.PENDING_RECONCILIATION
    )
    _set_reconciliation_age(refund_database.engine, operation_id, NOW)

    with Session(refund_database.engine) as session:
        result = refund_service.reconcile_refund_operation(
            session, operation_id, LookupStub(_result(RefundStatus.REJECTED)), CLOCK
        )
        order = session.scalar(select(Order).join(Ticket).where(Ticket.id == ticket_id))
        assert order is not None
        operations = refund_repository.list_for_order(session, order.id)

    assert result.operation is not None
    assert result.operation.status == RefundOperationStatus.FAILED.value
    assert (
        refund_service.available_balance_minor(order.paid_amount_minor, operations)
        == order.paid_amount_minor
    )
    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
    assert ticket is not None and ticket.status == TicketStatus.FAILED.value


def test_lookup_timeout_leaves_reconciliation_state_and_timestamps_unchanged(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.PENDING_RECONCILIATION
    )
    started_at = NOW - timedelta(hours=2)
    _set_reconciliation_age(refund_database.engine, operation_id, started_at)
    provider = LookupStub(error=PaymentLookupUnavailableError())

    with Session(refund_database.engine) as session:
        before = refund_repository.for_id(session, operation_id)
        ticket_before = session.get(Ticket, ticket_id)
        run_before = session.get(WorkflowRun, run_id)
        assert before is not None and ticket_before is not None and run_before is not None
        result = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)
        after = refund_repository.for_id(session, operation_id)
        ticket_after = session.get(Ticket, ticket_id)
        run_after = session.get(WorkflowRun, run_id)

    assert result.operation is not None and after is not None
    assert after.status == before.status
    assert after.reconciliation_started_at == started_at
    assert after.reconciliation_escalated_at is None
    assert ticket_after is not None and ticket_after.status == ticket_before.status
    assert run_after is not None and run_after.status == run_before.status
    assert provider.create_calls == []


def test_provider_amount_mismatch_stays_reconciling_and_escalates_ticket(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.PROCESSING
    )
    _set_reconciliation_age(
        refund_database.engine,
        operation_id,
        NOW - timedelta(minutes=5),
        provider_reference="stored-reference",
    )
    with Session(refund_database.engine) as session, session.begin():
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        run.status = RunStatus.AWAITING_RECONCILIATION.value
    provider = LookupStub(
        _result(
            RefundStatus.CONFIRMED,
            amount_minor=249899,
            provider_reference="different-reference",
        )
    )

    with Session(refund_database.engine) as session:
        result = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)
        ticket = session.get(Ticket, ticket_id)
        events = tuple(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "provider_record_mismatch",
                )
            )
        )

    assert result.operation is not None
    assert result.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert result.escalated is True
    assert result.operation.reconciliation_started_at == NOW - timedelta(minutes=5)
    assert result.operation.reconciliation_escalated_at == NOW
    assert ticket is not None and ticket.status == TicketStatus.ESCALATED.value
    assert len(events) == 1
    assert events[0].redacted_payload == {
        "status": RefundOperationStatus.PENDING_RECONCILIATION.value
    }


@pytest.mark.parametrize(
    ("age", "expected_ticket", "expected_escalated"),
    [
        (timedelta(hours=24) - timedelta(microseconds=1), TicketStatus.BEING_CHECKED, False),
        (timedelta(hours=24) + timedelta(microseconds=1), TicketStatus.ESCALATED, True),
    ],
)
def test_reconciliation_age_boundary_uses_first_entry_and_clock(
    refund_database: MigrationControl,
    age: timedelta,
    expected_ticket: TicketStatus,
    expected_escalated: bool,
) -> None:
    from app.services import refund_service, ticket_service

    _approval, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine,
        proposal_id,
        ticket_id,
        RefundOperationStatus.PENDING_RECONCILIATION,
    )
    _set_reconciliation_age(refund_database.engine, operation_id, NOW - age)
    provider = LookupStub()

    with Session(refund_database.engine) as session:
        result = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        message = ticket_service.status_text_for_ticket(session, ticket)

    assert result.operation is not None
    assert result.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert result.escalated is expected_escalated
    assert ticket is not None and ticket.status == expected_ticket.value
    if expected_escalated:
        assert result.operation.reconciliation_started_at == NOW - age
        assert result.operation.reconciliation_escalated_at == NOW
        assert message == "A support specialist is reviewing your case."
    else:
        assert result.operation.reconciliation_escalated_at is None
        assert message == "We couldn't confirm the refund outcome yet. The case is being checked."


def test_timeout_after_accept_then_restart_reconciles_one_provider_refund(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    approval_id, proposal_id, _run_id, _ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    provider = TimeoutAfterAcceptProvider()
    with Session(refund_database.engine) as session:
        first = refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert first.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert len(provider.create_calls) == 1

    with Session(refund_database.engine) as session:
        recovered = refund_service.reconcile_refund_operation(
            session, first.operation.id, provider, CLOCK
        )

    assert recovered.operation is not None
    assert recovered.operation.status == RefundOperationStatus.PROCESSING.value
    assert provider.create_calls == [(f"proposal:{proposal_id}", 249900)]
    assert provider.lookup_calls == [f"proposal:{proposal_id}"]
    assert len(provider.records) == 1


def test_submitted_not_found_retries_once_with_stored_key(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    _approval, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.SUBMITTED
    )
    provider = LookupStub(retry_result=_result(RefundStatus.CONFIRMED))

    with Session(refund_database.engine) as session:
        result = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)

    assert provider.lookup_keys == [f"proposal:{proposal_id}"]
    assert provider.create_calls == [(f"proposal:{proposal_id}", 249900)]
    assert result.provider_called is True
    assert result.operation is not None
    assert result.operation.idempotency_key == f"proposal:{proposal_id}"
    assert result.operation.status == RefundOperationStatus.SUCCEEDED.value


def test_two_simultaneous_recoveries_record_one_refund_transition(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine,
        proposal_id,
        ticket_id,
        RefundOperationStatus.PENDING_RECONCILIATION,
    )
    _set_reconciliation_age(refund_database.engine, operation_id, NOW)
    provider = LookupStub(_result(RefundStatus.CONFIRMED))

    def recover() -> None:
        with Session(refund_database.engine) as session:
            refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(recover)
        second = pool.submit(recover)
        first.result(timeout=10)
        second.result(timeout=10)

    with Session(refund_database.engine) as session:
        operation = refund_repository.for_id(session, operation_id)
        audit = tuple(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "provider_record_reconciled",
                )
            )
        )
    assert operation is not None and operation.status == RefundOperationStatus.SUCCEEDED.value
    assert len(audit) == 1
    assert provider.create_calls == []


def test_two_simultaneous_executions_create_one_operation_and_one_provider_call(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    approval_id, _proposal_id, _run_id, _ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    provider = PaymentStub()
    provider.wait_on_call = True

    def execute() -> bool:
        with Session(refund_database.engine) as session:
            return refund_service.execute_approved_refund(
                session, approval_id, provider, CLOCK
            ).provider_called

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(execute)
        assert provider.started.wait(timeout=5)
        second = pool.submit(execute)
        second_result = second.result(timeout=5)
        provider.release.set()
        first_result = first.result(timeout=5)
    results = [first_result, second_result]
    assert sorted(results) == [False, True]
    assert len(provider.calls) == 1
    with Session(refund_database.engine) as session:
        operations = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.proposal_id == _proposal_id)
            )
        )
    assert len(operations) == 1


def test_stored_amount_is_sent_and_existing_refund_prevents_balance_overrun(
    refund_database: MigrationControl,
) -> None:
    from app.services import approval_service, refund_service

    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    with Session(refund_database.engine) as session, session.begin():
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        order = session.get(Order, ticket.order_id)
        returned = session.scalar(select(Return).where(Return.order_id == ticket.order_id))
        assert order is not None and returned is not None
        existing_proposal = ActionProposal(
            run_id=_run_id,
            action_type="request_refund_approval",
            status="approved",
            payload={"synthetic": "already-succeeded"},
            payload_hash="0" * 64,
            amount_minor=1,
            currency="INR",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(existing_proposal)
        session.flush()
        session.add(
            RefundOperation(
                order_id=order.id,
                return_id=returned.id,
                proposal_id=existing_proposal.id,
                amount_minor=1,
                currency="INR",
                idempotency_key=f"prior:{uuid4().hex}",
                status=RefundOperationStatus.SUCCEEDED.value,
                created_at=NOW,
                updated_at=NOW,
            )
        )
    provider = PaymentStub()
    with pytest.raises(approval_service.ApprovalFactsChangedError):
        with Session(refund_database.engine) as session:
            refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert provider.calls == []
    with Session(refund_database.engine) as session:
        assert refund_repository.for_proposal(session, proposal_id) is None
        existing = tuple(
            session.scalars(
                select(RefundOperation).where(
                    RefundOperation.order_id
                    == session.scalar(select(Ticket.order_id).where(Ticket.id == ticket_id))
                )
            )
        )
    assert sum(row.amount_minor for row in existing) == 1


def test_ticket_update_failure_after_provider_success_keeps_refund_succeeded(
    refund_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import refund_service, ticket_service

    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    original = ticket_service.change_ticket_status
    call_count = 0

    def fail_final_update(*args: object, **kwargs: object) -> Ticket:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise ticket_service.TicketStatusGuardError("synthetic status update failure")
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ticket_service, "change_ticket_status", fail_final_update)
    provider = PaymentStub("normal")
    with Session(refund_database.engine) as session:
        result = refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert result.operation.status == RefundOperationStatus.SUCCEEDED.value
    assert result.ticket_updated is False
    assert result.provider_called is True
    assert len(provider.calls) == 1
    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
        operation = refund_repository.for_proposal(session, proposal_id)
    assert ticket is not None and ticket.status == TicketStatus.PROCESSING.value
    assert operation is not None and operation.status == RefundOperationStatus.SUCCEEDED.value
