"""Guarded PostgreSQL tests for approved refund execution."""

from __future__ import annotations

from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, Lock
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
    Message,
    Order,
    OrderItem,
    PolicyChunk,
    PolicyDocument,
    RefundOperation,
    Return,
    Ticket,
    TicketNote,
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
from app.domain.state_machines import RESERVED_REFUND_STATUSES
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
        self.calls_lock = Lock()

    def create_refund(
        self,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> RefundResult:
        with self.calls_lock:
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


class TimeoutThenConfirmedProvider:
    def __init__(self) -> None:
        self.records: dict[str, RefundResult] = {}
        self.create_calls: list[tuple[str, int]] = []
        self.lookup_keys: list[str] = []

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
        self.records[idempotency_key] = RefundResult(
            provider_reference="mock-confirmed-after-restart",
            status=RefundStatus.ACCEPTED,
            amount_minor=amount_minor,
            currency="INR",
        )
        from app.clients.errors import PaymentOutcomeUnknownError

        raise PaymentOutcomeUnknownError

    def get_refund_by_key(self, idempotency_key: str) -> RefundResult:
        self.lookup_keys.append(idempotency_key)
        prior = self.records[idempotency_key]
        result = prior.model_copy(update={"status": RefundStatus.CONFIRMED})
        self.records[idempotency_key] = result
        return result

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


def _approved_case(
    engine: Engine,
    *,
    order_id: UUID | None = None,
    amount_minor: int = 249900,
) -> tuple[UUID, UUID, UUID, UUID, UUID]:
    run_id, ticket_id = uuid4(), uuid4()
    with Session(engine) as session, session.begin():
        owner = session.scalar(select(User).where(User.email == "ananya.customer@example.test"))
        reviewer = session.scalar(select(User).where(User.email == "reena.reviewer@example.test"))
        customer = (
            session.scalar(select(Customer).where(Customer.user_id == owner.id)) if owner else None
        )
        order = (
            session.get(Order, order_id)
            if order_id is not None
            else session.scalar(select(Order).where(Order.display_id == "ORD102"))
        )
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
            "amount_minor": amount_minor,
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
            amount_minor=amount_minor,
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


def _synthetic_order(
    engine: Engine,
    *,
    item_amount_minor: int,
    paid_amount_minor: int = 249900,
) -> UUID:
    """Create a seeded-customer order with deterministic eligible return facts."""
    with Session(engine) as session, session.begin():
        template = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert template is not None
        template_return = session.scalar(select(Return).where(Return.order_id == template.id))
        assert template_return is not None
        order = Order(
            display_id=f"ORD-P38-{uuid4().hex}",
            customer_id=template.customer_id,
            status=template.status,
            shipment_status=template.shipment_status,
            currency=template.currency,
            paid_amount_minor=paid_amount_minor,
            purchased_at=template.purchased_at,
            delivered_at=template.delivered_at,
            estimated_delivery=template.estimated_delivery,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(order)
        session.flush()
        session.add(
            OrderItem(
                order_id=order.id,
                product_name="Synthetic concurrency item",
                quantity=1,
                paid_amount_minor=item_amount_minor,
                created_at=NOW,
            )
        )
        session.add(
            Return(
                order_id=order.id,
                status=template_return.status,
                requested_at=template_return.requested_at,
                received_at=template_return.received_at,
                inspection_status=template_return.inspection_status,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        return order.id


def _race_approved_refunds(
    engine: Engine,
    approval_ids: tuple[UUID, UUID],
    provider: PaymentStub,
) -> list[tuple[bool | None, Exception | None]]:
    from app.services import refund_service

    start = Barrier(2)
    one_finished = Event()

    def execute(approval_id: UUID) -> tuple[bool | None, Exception | None]:
        try:
            start.wait(timeout=10)
            with Session(engine) as session:
                result = refund_service.execute_approved_refund(
                    session, approval_id, provider, CLOCK
                )
            return result.provider_called, None
        except Exception as error:
            return None, error
        finally:
            one_finished.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute, approval_id) for approval_id in approval_ids]
        try:
            assert provider.started.wait(timeout=10)
            assert one_finished.wait(timeout=10)
        finally:
            provider.release.set()
        return [future.result(timeout=10) for future in futures]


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
    *,
    return_id: UUID | None = None,
) -> UUID:
    with Session(engine) as session, session.begin():
        ticket = session.get(Ticket, ticket_id)
        proposal = session.get(ActionProposal, proposal_id)
        assert ticket is not None and proposal is not None
        order = session.get(Order, ticket.order_id)
        assert order is not None
        returned = (
            session.get(Return, return_id)
            if return_id is not None
            else session.scalar(select(Return).where(Return.order_id == order.id))
        )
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

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.PENDING_RECONCILIATION
    )
    _set_reconciliation_age(refund_database.engine, operation_id, NOW)
    with Session(refund_database.engine) as session, session.begin():
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        run.status = RunStatus.AWAITING_RECONCILIATION.value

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
        run = session.get(WorkflowRun, run_id)
    assert ticket is not None and ticket.status == TicketStatus.FAILED.value
    assert run is not None and run.status == RunStatus.FAILED.value


def test_reconciled_failure_replay_is_noop_after_run_failed(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.PENDING_RECONCILIATION
    )
    _set_reconciliation_age(refund_database.engine, operation_id, NOW)
    with Session(refund_database.engine) as session, session.begin():
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        run.status = RunStatus.AWAITING_RECONCILIATION.value

    provider = LookupStub(_result(RefundStatus.REJECTED))
    with Session(refund_database.engine) as session:
        first = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)
        assert first.operation is not None
        first_status = first.operation.status
        second = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)

    assert first_status == RefundOperationStatus.FAILED.value
    assert second.operation is None
    assert provider.lookup_count == 1
    with Session(refund_database.engine) as session:
        operation = refund_repository.for_id(session, operation_id)
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
    assert operation is not None and operation.status == RefundOperationStatus.FAILED.value
    assert ticket is not None and ticket.status == TicketStatus.FAILED.value
    assert run is not None and run.status == RunStatus.FAILED.value


def test_reconciled_failure_status_updates_roll_back_together(
    refund_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import refund_service, run_service

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.PENDING_RECONCILIATION
    )
    _set_reconciliation_age(refund_database.engine, operation_id, NOW)
    with Session(refund_database.engine) as session, session.begin():
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        run.status = RunStatus.AWAITING_RECONCILIATION.value

    def fail_run_transition(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic run transition failure")

    monkeypatch.setattr(run_service, "transition_run", fail_run_transition)
    with Session(refund_database.engine) as session:
        with pytest.raises(RuntimeError):
            refund_service.reconcile_refund_operation(
                session, operation_id, LookupStub(_result(RefundStatus.REJECTED)), CLOCK
            )

    with Session(refund_database.engine) as session:
        operation = refund_repository.for_id(session, operation_id)
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
    assert operation is not None and operation.status == RefundOperationStatus.FAILED.value
    assert ticket is not None and ticket.status == TicketStatus.PROCESSING.value
    assert run is not None and run.status == RunStatus.AWAITING_RECONCILIATION.value


def test_unknown_reconciliation_keeps_run_and_ticket_in_checking_states(
    refund_database: MigrationControl,
) -> None:
    from app.clients.errors import PaymentOutcomeUnknownError
    from app.services import refund_service

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine, proposal_id, ticket_id, RefundOperationStatus.SUBMITTED
    )
    with Session(refund_database.engine) as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        run.status = RunStatus.AWAITING_RECONCILIATION.value
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        ticket.status = TicketStatus.BEING_CHECKED.value
        session.commit()
        before_run = RunStatus(run.status)
        before_ticket = session.get(Ticket, ticket_id)
        assert before_ticket is not None
        before_ticket_status = TicketStatus(before_ticket.status)

    provider = LookupStub(retry_error=PaymentOutcomeUnknownError())
    with Session(refund_database.engine) as session:
        result = refund_service.reconcile_refund_operation(session, operation_id, provider, CLOCK)
    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
        operation = refund_repository.for_id(session, operation_id)

    assert result.operation is not None
    assert result.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert ticket is not None and ticket.status == before_ticket_status.value
    assert run is not None and run.status == before_run.value
    assert before_ticket_status is TicketStatus.BEING_CHECKED
    assert operation is not None
    assert operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value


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

    _approval, proposal_id, run_id, ticket_id, _return_id = _approved_case(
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
        run = session.get(WorkflowRun, run_id)
        assert ticket is not None
        message = ticket_service.status_text_for_ticket(session, ticket)

    assert result.operation is not None
    assert result.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert result.escalated is expected_escalated
    assert ticket is not None and ticket.status == expected_ticket.value
    assert run is not None and run.status == RunStatus.AWAITING_RECONCILIATION.value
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


def test_reconciliation_success_uses_the_same_ticket_message_path(
    refund_database: MigrationControl,
) -> None:
    from app.services import refund_service

    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    provider = TimeoutThenConfirmedProvider()
    with Session(refund_database.engine) as session:
        first = refund_service.execute_approved_refund(session, approval_id, provider, CLOCK)
    assert first.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value

    with Session(refund_database.engine) as session:
        reconciled = refund_service.reconcile_refund_operation(
            session, first.operation.id, provider, CLOCK
        )
    assert reconciled.operation is not None
    assert reconciled.operation.status == RefundOperationStatus.SUCCEEDED.value
    assert reconciled.ticket_updated is True
    assert provider.create_calls == [(f"proposal:{proposal_id}", 249900)]
    assert provider.lookup_keys == [f"proposal:{proposal_id}"]

    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
        operations = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.proposal_id == proposal_id)
            )
        )
        messages = tuple(session.scalars(select(Message).where(Message.ticket_id == ticket_id)))
    assert ticket is not None and ticket.status == TicketStatus.RESOLVED.value
    assert len(operations) == 1
    assert len(messages) == 1
    assert messages[0].body == "Your refund of ₹2,499 was confirmed by the payment service."


def test_succeeded_refund_keeps_escalated_ticket_and_adds_one_reviewer_note(
    refund_database: MigrationControl,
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
    with Session(refund_database.engine) as session, session.begin():
        ticket_service.change_ticket_status(
            session,
            ticket_id,
            TicketStatus.PROCESSING,
            TicketStatus.BEING_CHECKED,
            NOW,
        )
        ticket_service.change_ticket_status(
            session,
            ticket_id,
            TicketStatus.BEING_CHECKED,
            TicketStatus.ESCALATED,
            NOW,
        )
    provider = LookupStub(_result(RefundStatus.CONFIRMED))

    with Session(refund_database.engine) as session:
        result = refund_service.reconcile_refund_operation(
            session, operation_id, provider, CLOCK
        )
    assert result.operation is not None
    assert result.operation.status == RefundOperationStatus.SUCCEEDED.value
    assert result.ticket_updated is True
    assert provider.lookup_keys == [f"proposal:{proposal_id}"]
    assert provider.create_calls == []

    with Session(refund_database.engine) as session:
        retry_count = refund_service.retry_succeeded_ticket_updates(session, CLOCK)
    assert retry_count == 1

    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
        operation = refund_repository.for_id(session, operation_id)
        notes = tuple(
            session.scalars(select(TicketNote).where(TicketNote.ticket_id == ticket_id))
        )
        messages = tuple(session.scalars(select(Message).where(Message.ticket_id == ticket_id)))
    assert ticket is not None and ticket.status == TicketStatus.ESCALATED.value
    assert operation is not None and operation.status == RefundOperationStatus.SUCCEEDED.value
    assert len(notes) == 1
    assert notes[0].body == "refund confirmed by the payment service; mark handled"
    assert notes[0].kind == "system_refund_confirmed"
    assert messages == ()
    with Session(refund_database.engine) as session:
        retry_count = refund_service.retry_succeeded_ticket_updates(session, CLOCK)
    with Session(refund_database.engine) as session:
        replayed_notes = tuple(
            session.scalars(select(TicketNote).where(TicketNote.ticket_id == ticket_id))
        )
    assert retry_count == 1
    assert len(replayed_notes) == 1


def test_one_failed_ticket_update_does_not_block_the_rest_of_the_recovery_batch(
    refund_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import refund_service, ticket_service

    first_case = _approved_case(refund_database.engine)
    second_case = _approved_case(refund_database.engine)
    first_proposal, first_ticket = first_case[1], first_case[3]
    second_proposal, second_ticket = second_case[1], second_case[3]
    _insert_operation(
        refund_database.engine,
        first_proposal,
        first_ticket,
        RefundOperationStatus.SUCCEEDED,
    )
    with Session(refund_database.engine) as session, session.begin():
        second_ticket_row = session.get(Ticket, second_ticket)
        assert second_ticket_row is not None
        second_order_id = uuid4()
        second_return_id = uuid4()
        session.add(
            Order(
                id=second_order_id,
                display_id=f"ORD-P36-{uuid4().hex}",
                customer_id=second_ticket_row.customer_id,
                status="delivered",
                shipment_status="delivered",
                currency="INR",
                paid_amount_minor=249900,
                purchased_at=NOW,
                delivered_at=NOW,
                estimated_delivery=None,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        second_ticket_row.order_id = second_order_id
        session.add(
            Return(
                id=second_return_id,
                order_id=second_order_id,
                status="received",
                requested_at=NOW,
                received_at=NOW,
                inspection_status="passed",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    _insert_operation(
        refund_database.engine,
        second_proposal,
        second_ticket,
        RefundOperationStatus.SUCCEEDED,
        return_id=second_return_id,
    )
    original = ticket_service.change_ticket_status
    attempts: dict[UUID, int] = {}

    def fail_first(
        session: Session,
        ticket_id: UUID,
        expected: TicketStatus,
        target: TicketStatus,
        now: datetime,
        *,
        verified_answer_delivered: bool = False,
    ) -> Ticket:
        attempts[ticket_id] = attempts.get(ticket_id, 0) + 1
        if ticket_id == first_ticket and target is TicketStatus.RESOLVED:
            raise ticket_service.TicketStatusGuardError("synthetic one-ticket failure")
        return original(
            session,
            ticket_id,
            expected,
            target,
            now,
            verified_answer_delivered=verified_answer_delivered,
        )

    monkeypatch.setattr(ticket_service, "change_ticket_status", fail_first)
    with Session(refund_database.engine) as session:
        updated = refund_service.retry_succeeded_ticket_updates(session, CLOCK)

    assert updated == 1
    assert attempts == {first_ticket: 1, second_ticket: 1}
    with Session(refund_database.engine) as session:
        first = session.get(Ticket, first_ticket)
        second = session.get(Ticket, second_ticket)
        first_messages = tuple(
            session.scalars(select(Message).where(Message.ticket_id == first_ticket))
        )
        second_messages = tuple(
            session.scalars(select(Message).where(Message.ticket_id == second_ticket))
        )
    assert first is not None and first.status == TicketStatus.PROCESSING.value
    assert second is not None and second.status == TicketStatus.RESOLVED.value
    assert first_messages == ()
    assert len(second_messages) == 1


def test_ticket_update_retry_ignores_processing_refunds(
    refund_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import refund_service

    _approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    operation_id = _insert_operation(
        refund_database.engine,
        proposal_id,
        ticket_id,
        RefundOperationStatus.PROCESSING,
    )
    attempted: list[UUID] = []

    def record_attempt(
        session: Session, candidate_id: UUID, clock: FixedClock
    ) -> bool:
        attempted.append(candidate_id)
        return True

    monkeypatch.setattr(refund_service, "_update_ticket_for_operation", record_attempt)
    with Session(refund_database.engine) as session:
        updated_count = refund_service.retry_succeeded_ticket_updates(session, CLOCK)

    assert updated_count == 0
    assert attempted == []
    with Session(refund_database.engine) as session:
        operation = refund_repository.for_id(session, operation_id)
        ticket = session.get(Ticket, ticket_id)
    assert operation is not None and operation.status == RefundOperationStatus.PROCESSING.value
    assert ticket is not None and ticket.status == TicketStatus.PROCESSING.value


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


def test_each_audit_write_path_locks_rows_in_the_required_order(
    refund_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.db.repositories import approval_repository
    from app.services import refund_service

    lock_orders: list[tuple[str, ...]] = []
    active_lock_order: list[str] | None = None
    real_lock_context = refund_service._lock_audit_write_context
    real_get_order = approval_repository.get_order
    real_get_ticket = approval_repository.get_ticket
    real_get_run = approval_repository.get_run
    real_get_proposal = approval_repository.get_proposal
    real_get_operation = refund_repository.for_id

    def record_lock_context(
        session: Session, operation_id: UUID
    ) -> tuple[WorkflowRun, Ticket, ActionProposal, RefundOperation] | None:
        nonlocal active_lock_order
        active_lock_order = []
        try:
            return real_lock_context(session, operation_id)
        finally:
            assert active_lock_order is not None
            lock_orders.append(tuple(active_lock_order))
            active_lock_order = None

    def get_order(
        session: Session, order_id: UUID, *, for_update: bool = False
    ) -> Order | None:
        if active_lock_order is not None and for_update:
            active_lock_order.append("Order")
        return real_get_order(session, order_id, for_update=for_update)

    def get_ticket(
        session: Session, ticket_id: UUID, *, for_update: bool = False
    ) -> Ticket | None:
        if active_lock_order is not None and for_update:
            active_lock_order.append("Ticket")
        return real_get_ticket(session, ticket_id, for_update=for_update)

    def get_run(
        session: Session, run_id: UUID, *, for_update: bool = False
    ) -> WorkflowRun | None:
        if active_lock_order is not None and for_update:
            active_lock_order.append("Run")
        return real_get_run(session, run_id, for_update=for_update)

    def get_proposal(
        session: Session, proposal_id: UUID, *, for_update: bool = False
    ) -> ActionProposal | None:
        if active_lock_order is not None and for_update:
            active_lock_order.append("Proposal")
        return real_get_proposal(session, proposal_id, for_update=for_update)

    def get_operation(
        session: Session, operation_id: UUID, *, for_update: bool = False
    ) -> RefundOperation | None:
        if active_lock_order is not None and for_update:
            active_lock_order.append("RefundOperation")
        return real_get_operation(session, operation_id, for_update=for_update)

    monkeypatch.setattr(refund_service, "_lock_audit_write_context", record_lock_context)
    monkeypatch.setattr(approval_repository, "get_order", get_order)
    monkeypatch.setattr(approval_repository, "get_ticket", get_ticket)
    monkeypatch.setattr(approval_repository, "get_run", get_run)
    monkeypatch.setattr(approval_repository, "get_proposal", get_proposal)
    monkeypatch.setattr(refund_repository, "for_id", get_operation)

    def clear_test_operation() -> None:
        with Session(refund_database.engine) as session, session.begin():
            session.query(RefundOperation).delete()

    execution_approval, _proposal_id, _run_id, _ticket_id, _return_id = _approved_case(
        refund_database.engine
    )
    with Session(refund_database.engine) as session:
        refund_service.execute_approved_refund(session, execution_approval, PaymentStub(), CLOCK)
    clear_test_operation()

    _approval, reconcile_proposal, _run_id, reconcile_ticket, _return_id = _approved_case(
        refund_database.engine
    )
    reconcile_operation = _insert_operation(
        refund_database.engine,
        reconcile_proposal,
        reconcile_ticket,
        RefundOperationStatus.PENDING_RECONCILIATION,
    )
    with Session(refund_database.engine) as session:
        refund_service.reconcile_refund_operation(
            session, reconcile_operation, LookupStub(_result(RefundStatus.CONFIRMED)), CLOCK
        )
    clear_test_operation()

    _approval, escalate_proposal, _run_id, escalate_ticket, _return_id = _approved_case(
        refund_database.engine
    )
    escalate_operation = _insert_operation(
        refund_database.engine,
        escalate_proposal,
        escalate_ticket,
        RefundOperationStatus.PENDING_RECONCILIATION,
    )
    with Session(refund_database.engine) as session:
        refund_service._escalate_reconciliation_ticket(session, escalate_operation, CLOCK)

    expected = ("Order", "Ticket", "Run", "Proposal", "RefundOperation")
    assert lock_orders == [expected, expected, expected]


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


@pytest.mark.parametrize("race_number", range(1, 21))
def test_same_order_concurrent_reservations_never_exceed_paid_amount(
    refund_database: MigrationControl,
    race_number: int,
) -> None:
    del race_number
    order_id = _synthetic_order(refund_database.engine, item_amount_minor=150000)
    first_approval, first_proposal, _run, _ticket, first_return = _approved_case(
        refund_database.engine, order_id=order_id, amount_minor=150000
    )
    second_approval, second_proposal, _run, _ticket, second_return = _approved_case(
        refund_database.engine, order_id=order_id, amount_minor=150000
    )
    assert first_return == second_return

    provider = PaymentStub()
    provider.wait_on_call = True
    reservation_at_dispatch: list[RefundOperationStatus] = []

    def check_one_reservation_before_call(_key: str, _amount: int) -> None:
        with Session(refund_database.engine) as session:
            order = session.get(Order, order_id)
            assert order is not None
            operations = tuple(
                session.scalars(
                    select(RefundOperation).where(RefundOperation.order_id == order_id)
                )
            )
        assert len(operations) == 1
        counted = tuple(
            operation
            for operation in operations
            if RefundOperationStatus(operation.status) in RESERVED_REFUND_STATUSES
            or RefundOperationStatus(operation.status) is RefundOperationStatus.SUCCEEDED
        )
        assert sum(operation.amount_minor for operation in counted) <= order.paid_amount_minor
        reservation_at_dispatch.append(RefundOperationStatus(operations[0].status))

    provider.before_call = check_one_reservation_before_call
    from app.services import approval_service

    outcomes = _race_approved_refunds(
        refund_database.engine, (first_approval, second_approval), provider
    )
    winners = [provider_called for provider_called, error in outcomes if error is None]
    errors = [error for _provider_called, error in outcomes if error is not None]
    assert winners == [True]
    assert len(errors) == 1
    assert isinstance(errors[0], approval_service.ApprovalFactsChangedError)
    assert len(provider.calls) == 1
    assert sum(amount for _key, amount in provider.calls) == 150000
    assert reservation_at_dispatch == [RefundOperationStatus.SUBMITTED]

    with Session(refund_database.engine) as session:
        order = session.get(Order, order_id)
        operations = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.order_id == order_id)
            )
        )
    assert order is not None
    assert 150000 + 150000 > order.paid_amount_minor
    assert len(operations) == 1
    assert operations[0].proposal_id in {first_proposal, second_proposal}
    reserved_and_succeeded = tuple(
        operation
        for operation in operations
        if RefundOperationStatus(operation.status) in RESERVED_REFUND_STATUSES
        or RefundOperationStatus(operation.status) is RefundOperationStatus.SUCCEEDED
    )
    assert sum(operation.amount_minor for operation in reserved_and_succeeded) <= (
        order.paid_amount_minor
    )


def test_active_refund_return_unique_index_rejects_second_operation(
    refund_database: MigrationControl,
) -> None:
    from sqlalchemy.exc import IntegrityError

    first_approval, first_proposal, _run, first_ticket, first_return = _approved_case(
        refund_database.engine
    )
    second_approval, second_proposal, _run, second_ticket, second_return = _approved_case(
        refund_database.engine
    )
    assert first_approval != second_approval
    assert first_proposal != second_proposal
    assert first_return == second_return
    _insert_operation(
        refund_database.engine,
        first_proposal,
        first_ticket,
        RefundOperationStatus.RESERVED,
    )

    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, second_ticket)
        proposal = session.get(ActionProposal, second_proposal)
        assert ticket is not None and proposal is not None
        order = session.get(Order, ticket.order_id)
        assert order is not None
        session.add(
            RefundOperation(
                order_id=order.id,
                return_id=second_return,
                proposal_id=proposal.id,
                amount_minor=proposal.amount_minor,
                currency=proposal.currency,
                idempotency_key=f"proposal:{proposal.id}",
                status=RefundOperationStatus.RESERVED.value,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        with pytest.raises(IntegrityError) as error:
            session.flush()
        diagnostic = getattr(error.value.orig, "diag", None)
        assert diagnostic is not None
        assert diagnostic.constraint_name == "uq_refund_operations_active_return"
        session.rollback()

    with Session(refund_database.engine) as session:
        operations = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.return_id == first_return)
            )
        )
    assert len(operations) == 1
    assert operations[0].proposal_id == first_proposal


@pytest.mark.parametrize("race_number", range(1, 21))
def test_same_return_race_has_one_typed_loser_and_no_loser_provider_call(
    refund_database: MigrationControl,
    race_number: int,
) -> None:
    del race_number
    order_id = _synthetic_order(refund_database.engine, item_amount_minor=249900)
    first_approval, first_proposal, _run, _ticket, first_return = _approved_case(
        refund_database.engine, order_id=order_id
    )
    second_approval, second_proposal, _run, _ticket, second_return = _approved_case(
        refund_database.engine, order_id=order_id
    )
    assert first_return == second_return

    provider = PaymentStub()
    provider.wait_on_call = True
    reservation_at_dispatch: list[RefundOperationStatus] = []

    def check_one_return_operation_before_call(_key: str, _amount: int) -> None:
        with Session(refund_database.engine) as session:
            operations = tuple(
                session.scalars(
                    select(RefundOperation).where(RefundOperation.return_id == first_return)
                )
            )
        assert len(operations) == 1
        reservation_at_dispatch.append(RefundOperationStatus(operations[0].status))

    provider.before_call = check_one_return_operation_before_call
    from app.services import approval_service

    outcomes = _race_approved_refunds(
        refund_database.engine, (first_approval, second_approval), provider
    )
    winners = [provider_called for provider_called, error in outcomes if error is None]
    errors = [error for _provider_called, error in outcomes if error is not None]
    assert winners == [True]
    assert len(errors) == 1
    assert isinstance(errors[0], approval_service.ApprovalFactsChangedError)
    assert len(provider.calls) == 1
    assert reservation_at_dispatch == [RefundOperationStatus.SUBMITTED]

    with Session(refund_database.engine) as session:
        operations = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.order_id == order_id)
            )
        )
    assert len(operations) == 1
    assert operations[0].proposal_id in {first_proposal, second_proposal}


@pytest.mark.parametrize("race_number", range(1, 21))
def test_different_orders_can_reach_provider_concurrently(
    refund_database: MigrationControl,
    race_number: int,
) -> None:
    del race_number
    first_order_id = _synthetic_order(refund_database.engine, item_amount_minor=100000)
    second_order_id = _synthetic_order(refund_database.engine, item_amount_minor=100000)
    first_approval, _first_proposal, _run, _ticket, _return = _approved_case(
        refund_database.engine, order_id=first_order_id, amount_minor=100000
    )
    second_approval, _second_proposal, _run, _ticket, _return = _approved_case(
        refund_database.engine, order_id=second_order_id, amount_minor=100000
    )

    provider = PaymentStub()
    provider_barrier = Barrier(2)

    def wait_for_other_order(_key: str, _amount: int) -> None:
        provider_barrier.wait(timeout=10)

    provider.before_call = wait_for_other_order
    outcomes = _race_approved_refunds(
        refund_database.engine, (first_approval, second_approval), provider
    )
    assert len(outcomes) == 2
    assert all(provider_called is True and error is None for provider_called, error in outcomes)
    assert len(provider.calls) == 2
    with Session(refund_database.engine) as session:
        operations = tuple(
            session.scalars(
                select(RefundOperation).where(
                    RefundOperation.order_id.in_((first_order_id, second_order_id))
                )
            )
        )
    assert len(operations) == 2
    assert {operation.order_id for operation in operations} == {
        first_order_id,
        second_order_id,
    }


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

    with Session(refund_database.engine) as session:
        retried = refund_service.retry_succeeded_ticket_updates(session, CLOCK)
    assert retried == 1

    with Session(refund_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
        operations = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.proposal_id == proposal_id)
            )
        )
        messages = tuple(session.scalars(select(Message).where(Message.ticket_id == ticket_id)))
    assert ticket is not None and ticket.status == TicketStatus.RESOLVED.value
    assert len(operations) == 1
    assert operations[0].status == RefundOperationStatus.SUCCEEDED.value
    assert len(provider.calls) == 1
    assert len(messages) == 1
    assert messages[0].workflow_key == f"refund-confirmed:{operations[0].id}"
    assert messages[0].body == "Your refund of ₹2,499 was confirmed by the payment service."

    with Session(refund_database.engine) as session:
        retried_again = refund_service.retry_succeeded_ticket_updates(session, CLOCK)
    assert retried_again == 0
    with Session(refund_database.engine) as session:
        remaining_messages = tuple(
            session.scalars(select(Message).where(Message.ticket_id == ticket_id))
        )
    assert len(remaining_messages) == 1
