"""Guarded PostgreSQL tests for workflow run start, resume and recovery."""

from __future__ import annotations

import logging
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.agents.llm_client import LLMTimeoutError
from app.api.deps import get_app_settings, get_clock, get_db_session
from app.clients.errors import EmbeddingUnavailableError
from app.clients.models import TrackingResult
from app.config import Settings
from app.db.models.models import (
    ActionProposal,
    Approval,
    AuditEvent,
    Customer,
    Order,
    OrderItem,
    RefundOperation,
    Return,
    Ticket,
    User,
    WorkflowRun,
)
from app.db.repositories import refund_repository
from app.domain.clock import FixedClock
from app.domain.enums import (
    EligibilityOutcome,
    InspectionStatus,
    RefundOperationStatus,
    ReturnStatus,
    RunStatus,
    TicketStatus,
)
from app.domain.status_messages import order_status_answer_message
from app.services import message_service, run_service, ticket_service
from app.services.chat_card_service import build_order_card
from app.services.ownership import NotFoundError
from app.services.proposal_service import proposal_payload_hash
from app.tools.results import OrderData, OrderItemData
from app.workflows.checkpointer import open_postgres_checkpointer
from app.workflows.graph import (
    WorkflowCheckpointMissingError,
    WorkflowCheckpointStateError,
    WorkflowHandler,
)
from app.workflows.runner import (
    PostgresWorkflowExecutor,
    RunNotResumableError,
    WorkflowConfigurationMissingError,
    WorkflowExecutor,
    WorkflowRunner,
)
from app.workflows.state import WorkflowState
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@127.0.0.1:5432/workflow_test"
TEST_SECRET = "P2-8-synthetic-test-secret-" + "r" * 48


@pytest.fixture(scope="module")
def prepared_test_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    """Upgrade and seed once for this module; runner tests need real PostgreSQL locks."""
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    yield migration_control


class SequenceExecutor:
    def __init__(self, *results: WorkflowState) -> None:
        self.results = list(results)
        self.calls: list[WorkflowState | Command[object]] = []
        self.lock = Lock()

    def invoke(self, state: WorkflowState | Command[object], *, run_id: str) -> WorkflowState:
        assert run_id
        with self.lock:
            self.calls.append(state)
            result = self.results.pop(0)
        return result


class ImmediateOrderStatusExecutor:
    """Complete a synthetic order answer synchronously through trusted services."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def invoke(self, state: WorkflowState | Command[object], *, run_id: str) -> WorkflowState:
        assert isinstance(state, dict)
        ticket_id = UUID(state["ticket_id"])
        order_id = UUID(state["order_id"])
        with Session(self.engine) as session:
            order = session.get(Order, order_id)
            assert order is not None
            items = tuple(
                OrderItemData(
                    product_name=item.product_name,
                    quantity=item.quantity,
                    paid_amount_minor=item.paid_amount_minor,
                )
                for item in session.scalars(select(OrderItem).where(OrderItem.order_id == order.id))
            )
            order_data = OrderData(
                display_id=order.display_id,
                order_status=order.status,
                shipment_status=order.shipment_status,
                carrier="Synthetic Carrier",
                tracking_reference="SYNTHETIC-TRACKING",
                estimated_delivery=order.estimated_delivery,
                currency="INR",
                paid_amount_minor=order.paid_amount_minor,
                items=items,
            )
        tracking = TrackingResult(
            order_reference=order_data.display_id,
            status="delivered",
            carrier="Synthetic Carrier",
            tracking_reference="SYNTHETIC-TRACKING",
        )
        status_text = order_status_answer_message(order_data.order_status, tracking.status)
        card = build_order_card(
            order_data,
            ticket_status=TicketStatus.RESOLVED,
            status_detail=status_text,
            tracking=tracking,
        )
        with Session(self.engine) as session:
            message_service.add_agent_card_message(
                session, ticket_id, card, f"{run_id}:order-status", CLOCK
            )
        with Session(self.engine) as session, session.begin():
            ticket = session.get(Ticket, ticket_id)
            assert ticket is not None
            ticket_service.change_ticket_status(
                session,
                ticket.id,
                TicketStatus.INVESTIGATING,
                TicketStatus.RESOLVED,
                NOW,
                verified_answer_delivered=True,
            )
        return {"run_status": RunStatus.COMPLETED.value}


class BlockingExecutor:
    def __init__(self, result: WorkflowState | None = None) -> None:
        self.started = Event()
        self.release = Event()
        self.calls = 0
        self.lock = Lock()
        self.result = result or {"run_status": RunStatus.COMPLETED.value}

    def invoke(self, state: WorkflowState | Command[object], *, run_id: str) -> WorkflowState:
        del state, run_id
        with self.lock:
            self.calls += 1
        self.started.set()
        self.release.wait(timeout=10)
        return self.result


class RaisingExecutor:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error or SyntheticWorkflowFailure("synthetic internal detail")

    def invoke(self, _state: WorkflowState | Command[object], *, run_id: str) -> WorkflowState:
        assert run_id
        raise self.error


class ExistingOperationRaisingExecutor:
    def __init__(
        self,
        engine: Engine,
        ticket_id: UUID,
        operation_status: RefundOperationStatus,
    ) -> None:
        self.engine = engine
        self.ticket_id = ticket_id
        self.operation_status = operation_status

    def invoke(self, _state: WorkflowState | Command[object], *, run_id: str) -> WorkflowState:
        with Session(self.engine) as session, session.begin():
            ticket = session.get(Ticket, self.ticket_id)
            assert ticket is not None
            order = session.get(Order, ticket.order_id)
            assert order is not None
            returned = Return(
                order_id=order.id,
                status=ReturnStatus.RECEIVED.value,
                requested_at=NOW,
                received_at=NOW,
                inspection_status=InspectionStatus.PASSED.value,
                created_at=NOW,
                updated_at=NOW,
            )
            session.add(returned)
            session.flush()
            payload: dict[str, object] = {
                "order_id": str(order.id),
                "amount_minor": 249900,
                "currency": "INR",
                "action_type": "request_refund_approval",
            }
            proposal = ActionProposal(
                run_id=UUID(run_id),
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
            session.add(
                RefundOperation(
                    order_id=order.id,
                    return_id=returned.id,
                    proposal_id=proposal.id,
                    amount_minor=249900,
                    currency="INR",
                    idempotency_key=f"runner-failure:{proposal.id}",
                    status=self.operation_status.value,
                    created_at=NOW,
                    updated_at=NOW,
                )
            )
        raise SyntheticWorkflowFailure("synthetic internal detail")


class InvalidCheckpointStateExecutor:
    def invoke(
        self,
        _state: WorkflowState | Command[object] | None,
        *,
        run_id: str,
    ) -> WorkflowState:
        assert run_id
        raise WorkflowCheckpointStateError


class SyntheticWorkflowFailure(RuntimeError):
    reason_code = "SYNTHETIC_WORKFLOW_FAILURE"


def _runner(
    engine: Engine,
    executor: WorkflowExecutor,
    *,
    timeout: float = 2,
    database_url: str | None = None,
) -> WorkflowRunner:
    del database_url
    return WorkflowRunner(
        engine=engine,
        session_factory=sessionmaker(engine, expire_on_commit=False),
        executor=executor,
        clock=CLOCK,
        max_request_time_seconds=timeout,
    )


def _new_ticket(
    engine: Engine, suffix: str, *, order_display_id: str = "ORD102"
) -> tuple[UUID, UUID, UUID, str]:
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.email == "ananya.customer@example.test"))
        assert user is not None
        customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
        assert customer is not None
        order = session.scalar(select(Order).where(Order.display_id == order_display_id))
        assert order is not None
        display_id = f"TKT-{suffix}"
        ticket = Ticket(
            display_id=display_id,
            customer_id=customer.id,
            order_id=order.id,
            category="refund_request",
            status=TicketStatus.RECEIVED.value,
            summary="Synthetic runner test ticket",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(ticket)
        session.commit()
        return ticket.id, customer.id, user.id, display_id


def _new_run(
    engine: Engine,
    *,
    customer_id: UUID,
    ticket_id: UUID,
    status: RunStatus,
) -> UUID:
    run_id = uuid4()
    with Session(engine) as session:
        session.add(
            WorkflowRun(
                id=run_id,
                ticket_id=ticket_id,
                thread_id=str(run_id),
                status=status.value,
                metrics={},
            )
        )
        session.commit()
    return run_id


def _ticket_and_run(engine: Engine, ticket_id: UUID, run_id: UUID) -> tuple[Ticket, WorkflowRun]:
    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
        assert ticket is not None and run is not None
        return ticket, run


def _http_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(UNUSED_DATABASE_URL),
        test_database_url=SecretStr(UNUSED_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-runner-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _http_client(engine: Engine, runner: WorkflowRunner) -> TestClient:
    app = build_test_app(workflow_runner=runner)

    def override_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = _http_settings
    app.dependency_overrides[get_clock] = lambda: CLOCK
    return TestClient(app, raise_server_exceptions=False)


def test_eligible_phase3_stub_waits_for_approval_but_ticket_stays_investigating(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91001")
    executor = SequenceExecutor({"run_status": "not_implemented_until_phase3"})
    runner = _runner(engine, executor)
    try:
        with Session(engine) as session:
            result = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        ticket, run = _ticket_and_run(engine, ticket_id, result.run.run_id)
        with Session(engine) as session:
            approvals = session.scalar(select(func.count()).select_from(Approval))
        assert result.run.status is RunStatus.WAITING_FOR_APPROVAL
        assert run.metrics == {"phase3_stub": True}
        assert ticket.status == TicketStatus.INVESTIGATING.value
        assert approvals == 0
    finally:
        runner.close()


def test_pending_reconciliation_keeps_run_awaiting_reconciliation(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, _customer_id, _user_id, _display_id = _new_ticket(engine, "91201")
    run_id = _new_run(
        engine,
        customer_id=uuid4(),
        ticket_id=ticket_id,
        status=RunStatus.RUNNING,
    )
    with Session(engine) as session, session.begin():
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        order = session.get(Order, ticket.order_id)
        assert order is not None
        return_row = session.scalar(select(Return).where(Return.order_id == order.id))
        reviewer = session.scalar(select(User).where(User.email == "reena.reviewer@example.test"))
        assert return_row is not None and reviewer is not None
        proposal = ActionProposal(
            run_id=run_id,
            action_type="request_refund_approval",
            status="approved",
            payload={"order_id": str(order.id), "amount_minor": 249900},
            payload_hash="a" * 64,
            amount_minor=249900,
            currency="INR",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(proposal)
        session.flush()
        operation = RefundOperation(
            order_id=order.id,
            return_id=return_row.id,
            proposal_id=proposal.id,
            amount_minor=249900,
            currency="INR",
            idempotency_key=f"p3-12:{uuid4().hex}",
            status=RefundOperationStatus.SUBMITTED.value,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(operation)
        session.flush()
        ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.RECEIVED,
            TicketStatus.INVESTIGATING,
            NOW,
        )
        ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.INVESTIGATING,
            TicketStatus.AWAITING_REVIEW,
            NOW,
        )
        ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.AWAITING_REVIEW,
            TicketStatus.PROCESSING,
            NOW,
        )
        operation.status = RefundOperationStatus.PENDING_RECONCILIATION.value
        ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.PROCESSING,
            TicketStatus.BEING_CHECKED,
            NOW,
        )

    runner = _runner(engine, SequenceExecutor())
    try:
        runner._save_result(
            run_id,
            {
                "run_status": RunStatus.AWAITING_RECONCILIATION.value,
                "execution_status": RefundOperationStatus.PENDING_RECONCILIATION.value,
            },
            None,
        )
        ticket, run = _ticket_and_run(engine, ticket_id, run_id)
        assert run.status == RunStatus.AWAITING_RECONCILIATION.value
        assert run.metrics is not None
        assert run.metrics["execution_status"] == RefundOperationStatus.PENDING_RECONCILIATION.value
        assert ticket.status == TicketStatus.BEING_CHECKED.value
    finally:
        runner.close()


def test_duplicate_start_reuses_the_same_active_run(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91002")
    runner = _runner(engine, SequenceExecutor({"run_status": "not_implemented_until_phase3"}))
    try:
        with Session(engine) as session:
            first = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        with Session(engine) as session:
            second = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        with Session(engine) as session:
            count = session.scalar(
                select(func.count())
                .select_from(WorkflowRun)
                .where(WorkflowRun.ticket_id == ticket_id)
            )
        assert first.run.run_id == second.run.run_id
        assert count == 1
    finally:
        runner.close()


def test_unexpected_workflow_failure_escalates_investigating_ticket_safely(
    prepared_test_database: MigrationControl,
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91010")
    runner = _runner(engine, RaisingExecutor())
    workflow_logger = logging.getLogger("app.workflows.runner")
    logger_was_disabled = workflow_logger.disabled
    workflow_logger.disabled = False
    try:
        with caplog.at_level(logging.WARNING, logger="app.workflows.runner"):
            with Session(engine) as session:
                result = runner.start(
                    session,
                    customer_id=customer_id,
                    authenticated_user_id=user_id,
                    ticket_display_id=display_id,
                )
            future = runner._get_future(result.run.run_id)
            assert future is not None
            future.result(timeout=5)
        ticket, run = _ticket_and_run(engine, ticket_id, result.run.run_id)
        assert run.status == RunStatus.FAILED.value
        assert run.metrics == {
            "failure_reason": "WORKFLOW_EXECUTION_FAILED",
            "reason_code": "WORKFLOW_EXECUTION_FAILED",
            "step_count": 0,
            "model_call_count": 0,
        }
        assert ticket.status == TicketStatus.ESCALATED.value
        assert "synthetic internal detail" not in str(run.metrics)
        failure_record = next(
            record
            for record in caplog.records
            if record.name == "app.workflows.runner"
            and record.getMessage().startswith(
                "Workflow run failed safely: class=SyntheticWorkflowFailure "
                "node=unknown code=WORKFLOW_EXECUTION_FAILED "
                "frames=app/workflows/runner.py:"
            )
        )
        assert getattr(failure_record, "exception_class", None) == "SyntheticWorkflowFailure"
        assert getattr(failure_record, "node_name", None) == "unknown"
        assert failure_record.exc_info is None
        assert "synthetic internal detail" not in failure_record.getMessage()
    finally:
        runner.close()
        workflow_logger.disabled = logger_was_disabled


@pytest.mark.parametrize(
    ("error", "expected_reason"),
    [
        (WorkflowConfigurationMissingError(), "CONFIG_MISSING"),
        (LLMTimeoutError(), "LLM_TIMEOUT"),
        (EmbeddingUnavailableError(), "EMBEDDING_UNAVAILABLE"),
    ],
)
def test_typed_workflow_failures_record_safe_reviewer_reason(
    prepared_test_database: MigrationControl,
    error: Exception,
    expected_reason: str,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, user_id, display_id = _new_ticket(
        engine, uuid4().hex[:8]
    )
    runner = _runner(engine, RaisingExecutor(error))
    try:
        with Session(engine) as session:
            result = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        ticket, run = _ticket_and_run(engine, ticket_id, result.run.run_id)
        assert run.status == RunStatus.FAILED.value
        assert run.metrics is not None
        assert run.metrics["failure_reason"] == expected_reason
        assert run.metrics["reason_code"] == expected_reason
        assert ticket.status == TicketStatus.ESCALATED.value
    finally:
        runner.close()


@pytest.mark.parametrize(
    ("operation_status", "order_display_id"),
    [
        (RefundOperationStatus.RESERVED, "ORD102"),
        (RefundOperationStatus.PROCESSING, "ORD103"),
        (RefundOperationStatus.UNKNOWN, "ORD104"),
    ],
)
def test_workflow_failure_does_not_touch_ticket_when_refund_operation_exists(
    prepared_test_database: MigrationControl,
    operation_status: RefundOperationStatus,
    order_display_id: str,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, user_id, display_id = _new_ticket(
        engine, uuid4().hex[:8], order_display_id=order_display_id
    )
    runner = _runner(
        engine,
        ExistingOperationRaisingExecutor(engine, ticket_id, operation_status),
    )
    try:
        with Session(engine) as session:
            result = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        ticket, run = _ticket_and_run(engine, ticket_id, result.run.run_id)
        assert run.status == RunStatus.FAILED.value
        assert run.metrics is not None
        assert run.metrics["reason_code"] == "WORKFLOW_EXECUTION_FAILED"
        with Session(engine) as session:
            assert refund_repository.ticket_has_refund_operation(session, ticket_id)
        assert ticket.status == TicketStatus.INVESTIGATING.value
    finally:
        runner.close()


def test_request_timeout_returns_current_run_status_while_work_continues(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    _ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91003")
    executor = BlockingExecutor()
    runner = _runner(engine, executor, timeout=0.05)
    try:
        with Session(engine) as session:
            result = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        assert executor.started.wait(timeout=2)
        assert result.completed_within_request is False
        assert result.run.status is RunStatus.RUNNING
        executor.release.set()
        future = runner._get_future(result.run.run_id)
        assert future is not None
        future.result(timeout=3)
        with Session(engine) as session:
            final = run_service.run_status_for_customer(session, customer_id, result.run.run_id)
        assert final.status is RunStatus.COMPLETED
    finally:
        executor.release.set()
        runner.close()


def test_resume_requires_same_owned_ticket_and_customer_information_wait(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91004")
    executor = SequenceExecutor(
        {"run_status": RunStatus.WAITING_FOR_CUSTOMER_INFO.value},
        {
            "run_status": RunStatus.COMPLETED.value,
            "eligibility_outcome": EligibilityOutcome.INELIGIBLE,
        },
    )
    runner = _runner(engine, executor)
    try:
        with Session(engine) as session:
            first = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        assert first.run.status is RunStatus.WAITING_FOR_CUSTOMER_INFO
        ticket, _run = _ticket_and_run(engine, ticket_id, first.run.run_id)
        assert ticket.status == TicketStatus.NEEDS_INFORMATION.value

        with Session(engine) as session:
            with pytest.raises(RunNotResumableError):
                runner.resume(
                    session,
                    customer_id=customer_id,
                    authenticated_user_id=user_id,
                    ticket_display_id=display_id,
                    run_id=uuid4(),
                    customer_reply="synthetic reply",
                )
        with Session(engine) as session:
            resumed = runner.resume(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
                run_id=first.run.run_id,
                customer_reply="synthetic reply",
            )
        ticket, run = _ticket_and_run(engine, ticket_id, first.run.run_id)
        assert resumed.run.run_id == first.run.run_id
        assert run.thread_id == str(first.run.run_id)
        assert run.status == RunStatus.COMPLETED.value
        assert ticket.status == TicketStatus.NOT_ELIGIBLE.value
        assert isinstance(executor.calls[1], Command)
    finally:
        runner.close()


def test_foreign_customer_cannot_start_ticket_run(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    _ticket_id, _customer_id, _user_id, display_id = _new_ticket(engine, "91005")
    with Session(engine) as session:
        bharat = session.scalar(
            select(Customer).join(User).where(User.email == "bharat.customer@example.test")
        )
        user = session.scalar(select(User).where(User.email == "bharat.customer@example.test"))
        assert bharat is not None and user is not None
        runner = _runner(engine, SequenceExecutor({"run_status": RunStatus.COMPLETED.value}))
        try:
            with pytest.raises(NotFoundError):
                runner.start(
                    session,
                    customer_id=bharat.id,
                    authenticated_user_id=user.id,
                    ticket_display_id=display_id,
                )
        finally:
            runner.close()


def test_ticket_creation_starts_run_and_polling_is_owner_scoped(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    runner = _runner(engine, SequenceExecutor({"run_status": "not_implemented_until_phase3"}))
    with _http_client(engine, runner) as client:
        login = client.post(
            "/auth/login",
            json={"email": "ananya.customer@example.test", "password": "FakeCustomerOne!2026"},
        )
        assert login.status_code == 200
        created = client.post(
            "/tickets",
            json={
                "category": "refund_request",
                "order_id": "ORD102",
                "message": "Synthetic request for a return update",
            },
        )
        assert created.status_code == 201
        created_body = created.json()
        assert created_body["run_status"] == RunStatus.WAITING_FOR_APPROVAL.value
        assert created_body["status"] == TicketStatus.INVESTIGATING.value
        run_id = created_body["run_id"]
        own_status = client.get(f"/runs/{run_id}")
        assert own_status.status_code == 200
        assert own_status.json()["status"] == RunStatus.WAITING_FOR_APPROVAL.value

        missing = client.get(f"/runs/{uuid4()}")
        assert missing.status_code == 404
        client.post(
            "/auth/logout",
        )
        assert (
            client.post(
                "/auth/login",
                json={"email": "bharat.customer@example.test", "password": "FakeCustomerTwo!2026"},
            ).status_code
            == 200
        )
        foreign = client.get(f"/runs/{run_id}")
        assert foreign.status_code == 404
        assert foreign.content == missing.content


def test_recovery_skips_customer_and_approval_waits(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    for suffix, status in (
        ("91006", RunStatus.WAITING_FOR_CUSTOMER_INFO),
        ("91007", RunStatus.WAITING_FOR_APPROVAL),
    ):
        ticket_id, customer_id, _user_id, _display_id = _new_ticket(engine, suffix)
        _new_run(engine, customer_id=customer_id, ticket_id=ticket_id, status=status)
    executor = SequenceExecutor({"run_status": RunStatus.COMPLETED.value})
    runner = _runner(engine, executor)
    try:
        assert runner.recover_unfinished() == 0
        assert executor.calls == []
    finally:
        runner.close()


def test_running_run_without_checkpoint_fails_with_audit_event(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, _user_id, _display_id = _new_ticket(engine, "91011")
    run_id = _new_run(
        engine,
        customer_id=customer_id,
        ticket_id=ticket_id,
        status=RunStatus.RUNNING,
    )
    executor = PostgresWorkflowExecutor(
        prepared_test_database.database_url,
        _checkpoint_handlers(),
        max_workflow_steps=32,
    )
    runner = _runner(engine, executor)
    try:
        assert runner.recover_unfinished() == 1
        future = runner._get_future(run_id)
        assert future is not None
        future.result(timeout=5)
    finally:
        runner.close()

    ticket, run = _ticket_and_run(engine, ticket_id, run_id)
    with Session(engine) as session:
        events = tuple(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "workflow_checkpoint_missing",
                )
            )
        )
    assert run.status == RunStatus.FAILED.value
    assert run.metrics is not None
    assert run.metrics["failure_reason"] == WorkflowCheckpointMissingError.reason_code
    assert ticket.status == TicketStatus.RECEIVED.value
    assert len(events) == 1
    assert events[0].redacted_payload == {}


def test_invalid_restored_checkpoint_state_fails_with_audit_event(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, _user_id, _display_id = _new_ticket(engine, "91012")
    run_id = _new_run(
        engine,
        customer_id=customer_id,
        ticket_id=ticket_id,
        status=RunStatus.RUNNING,
    )
    runner = _runner(engine, InvalidCheckpointStateExecutor())
    try:
        assert runner.recover_unfinished() == 1
        future = runner._get_future(run_id)
        assert future is not None
        future.result(timeout=5)
    finally:
        runner.close()

    ticket, run = _ticket_and_run(engine, ticket_id, run_id)
    with Session(engine) as session:
        events = tuple(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "workflow_checkpoint_state_invalid",
                )
            )
        )
    assert run.status == RunStatus.FAILED.value
    assert run.metrics is not None
    assert run.metrics["failure_reason"] == WorkflowCheckpointStateError.reason_code
    assert ticket.status == TicketStatus.RECEIVED.value
    assert len(events) == 1
    assert events[0].redacted_payload == {
        "reason_code": WorkflowCheckpointStateError.reason_code
    }


def test_fast_completed_order_status_run_is_included_in_ticket_create_response(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    runner = _runner(engine, ImmediateOrderStatusExecutor(engine), timeout=5)
    try:
        with _http_client(engine, runner) as client:
            login = client.post(
                "/auth/login",
                json={
                    "email": "ananya.customer@example.test",
                    "password": "FakeCustomerOne!2026",
                },
            )
            assert login.status_code == 200
            created = client.post(
                "/tickets",
                json={
                    "category": "order_status",
                    "order_id": "ORD102",
                    "message": "Where is my synthetic order?",
                },
            )
        assert created.status_code == 201
        body = created.json()
        assert body["run_status"] == RunStatus.COMPLETED.value
        assert body["status"] == TicketStatus.RESOLVED.value
        assert body["status_text"] == order_status_answer_message("delivered", "delivered")
    finally:
        runner.close()


def test_two_concurrent_recoveries_execute_a_run_only_once(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, _user_id, _display_id = _new_ticket(engine, "91008")
    run_id = _new_run(
        engine,
        customer_id=customer_id,
        ticket_id=ticket_id,
        status=RunStatus.RUNNING,
    )
    executor = BlockingExecutor({"run_status": "not_implemented_until_phase3"})
    first_runner = _runner(engine, executor)
    second_runner = _runner(engine, executor)
    recoveries = ThreadPoolExecutor(max_workers=2)
    try:
        first = recoveries.submit(first_runner.recover_unfinished)
        assert executor.started.wait(timeout=3)
        second = recoveries.submit(second_runner.recover_unfinished)
        first.result(timeout=3)
        second.result(timeout=3)
        assert executor.calls == 1
        executor.release.set()
        future = first_runner._get_future(run_id) or second_runner._get_future(run_id)
        assert future is not None
        future.result(timeout=3)
    finally:
        executor.release.set()
        recoveries.shutdown(wait=True)
        first_runner.close()
        second_runner.close()


def test_startup_recovery_reconciles_then_expires_then_resumes_even_when_provider_is_down(
    prepared_test_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import approval_service

    events: list[str] = []
    ticket_id, customer_id, _user_id, display_id = _new_ticket(
        prepared_test_database.engine, "91991"
    )
    run_id = _new_run(
        prepared_test_database.engine,
        customer_id=customer_id,
        ticket_id=ticket_id,
        status=RunStatus.RUNNING,
    )

    class RecoveryOrderExecutor:
        def reconcile_refunds(self) -> int:
            events.append("reconcile")
            raise RuntimeError("synthetic provider outage")

        def invoke(self, _state: WorkflowState | Command[object], *, run_id: str) -> WorkflowState:
            assert run_id
            events.append("resume")
            return {"run_status": RunStatus.COMPLETED.value}

    def expire_due(_session: Session, _clock: FixedClock) -> int:
        events.append("expire")
        return 0

    monkeypatch.setattr(approval_service, "expire_due_approvals", expire_due)
    runner = _runner(prepared_test_database.engine, RecoveryOrderExecutor())
    try:
        assert runner.recover_unfinished() == 1
        future = runner._get_future(run_id)
        assert future is not None
        future.result(timeout=5)
    finally:
        runner.close()

    assert events == ["reconcile", "expire", "resume"]


def _checkpoint_handlers() -> dict[str, WorkflowHandler]:
    from app.workflows.nodes.phase3_stubs import save_proposal_stub, wait_for_approval_stub
    from app.workflows.nodes.wait_for_customer import wait_for_customer

    def passthrough(_state: WorkflowState) -> dict[str, object]:
        return {}

    def ask(_state: WorkflowState) -> dict[str, object]:
        return {"pending_question": "Please share one synthetic detail."}

    def rules(state: WorkflowState) -> dict[str, object]:
        return {
            "eligibility_outcome": (
                EligibilityOutcome.INELIGIBLE
                if state.get("customer_reply")
                else EligibilityOutcome.NEEDS_INFORMATION
            )
        }

    return {
        "load_context": passthrough,
        "classify": passthrough,
        "gather_facts": passthrough,
        "retrieve_policy": passthrough,
        "run_rules": rules,
        "ask_customer": ask,
        "wait_for_customer": wait_for_customer,
        "answer_only": passthrough,
        "escalate": passthrough,
        "draft_proposal": passthrough,
        "validate_proposal": passthrough,
        "save_proposal": save_proposal_stub,
        "wait_for_approval": wait_for_approval_stub,
        "execute_refund": passthrough,
        "finish": passthrough,
    }


def test_unexpected_graph_node_failure_logs_class_and_checkpoint_node_without_details(
    prepared_test_database: MigrationControl,
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = prepared_test_database.engine
    _ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91013")
    handlers = _checkpoint_handlers()

    def fail_retrieval(_state: WorkflowState) -> dict[str, object]:
        raise RuntimeError("synthetic customer text https://private.invalid API_KEY=fake")

    handlers["retrieve_policy"] = fail_retrieval
    runner = _runner(
        engine,
        PostgresWorkflowExecutor(
            prepared_test_database.database_url,
            handlers,
            max_workflow_steps=25,
        ),
    )
    workflow_logger = logging.getLogger("app.workflows.runner")
    logger_was_disabled = workflow_logger.disabled
    workflow_logger.disabled = False
    try:
        with caplog.at_level(logging.WARNING, logger="app.workflows.runner"):
            with Session(engine) as session:
                result = runner.start(
                    session,
                    customer_id=customer_id,
                    authenticated_user_id=user_id,
                    ticket_display_id=display_id,
                )
            future = runner._get_future(result.run.run_id)
            assert future is not None
            future.result(timeout=5)

        failure_record = next(
            record
            for record in caplog.records
            if record.name == "app.workflows.runner"
            and record.getMessage().startswith(
                "Workflow run failed safely: class=RuntimeError "
                "node=retrieve_policy code=WORKFLOW_EXECUTION_FAILED "
                "frames=app/workflows/runner.py:"
            )
        )
        assert getattr(failure_record, "exception_class", None) == "RuntimeError"
        assert getattr(failure_record, "node_name", None) == "retrieve_policy"
        assert " <- app/workflows/graph.py:" in failure_record.getMessage()
        assert failure_record.exc_info is None
        assert "synthetic customer text" not in failure_record.getMessage()
        assert "private.invalid" not in failure_record.getMessage()
        assert "API_KEY" not in failure_record.getMessage()
    finally:
        runner.close()
        workflow_logger.disabled = logger_was_disabled


def test_failed_proposal_draft_escalates_ticket_without_saving_records(
    prepared_test_database: MigrationControl,
) -> None:
    engine = prepared_test_database.engine
    ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91014")
    handlers = _checkpoint_handlers()
    saved_records: list[str] = []

    def eligible_rules(_state: WorkflowState) -> dict[str, object]:
        return {"eligibility_outcome": EligibilityOutcome.ELIGIBLE}

    def failed_draft(_state: WorkflowState) -> dict[str, object]:
        return {
            "run_status": "failed",
            "error_details": {"reason_code": "DRAFT_REFERENCE_UNKNOWN"},
        }

    def escalated(_state: WorkflowState) -> dict[str, object]:
        return {"run_status": RunStatus.ESCALATED.value}

    def save_proposal(_state: WorkflowState) -> dict[str, object]:
        saved_records.extend(("proposal", "approval"))
        return {"proposal_id": "synthetic-proposal", "approval_id": "synthetic-approval"}

    handlers["run_rules"] = eligible_rules
    handlers["draft_proposal"] = failed_draft
    handlers["escalate"] = escalated
    handlers["save_proposal"] = save_proposal
    runner = _runner(
        engine,
        PostgresWorkflowExecutor(
            prepared_test_database.database_url,
            handlers,
            max_workflow_steps=25,
        ),
    )
    try:
        with Session(engine) as session:
            started = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        future = runner._get_future(started.run.run_id)
        assert future is not None
        future.result(timeout=5)

        ticket, run = _ticket_and_run(engine, ticket_id, started.run.run_id)
        assert ticket.status == TicketStatus.ESCALATED.value
        assert run.status == RunStatus.ESCALATED.value
        assert saved_records == []
        with Session(engine) as session:
            assert session.scalar(
                select(func.count()).select_from(ActionProposal).where(
                    ActionProposal.run_id == started.run.run_id
                )
            ) == 0
            assert session.scalar(
                select(func.count())
                .select_from(Approval)
                .join(ActionProposal, Approval.proposal_id == ActionProposal.id)
                .where(ActionProposal.run_id == started.run.run_id)
            ) == 0
    finally:
        runner.close()


def test_draft_failure_reason_is_preserved_in_metrics_and_safe_log(
    prepared_test_database: MigrationControl,
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = prepared_test_database.engine
    _ticket_id, customer_id, user_id, display_id = _new_ticket(engine, "91015")
    handlers = _checkpoint_handlers()

    def eligible_rules(_state: WorkflowState) -> dict[str, object]:
        return {"eligibility_outcome": EligibilityOutcome.ELIGIBLE}

    def failed_draft(_state: WorkflowState) -> dict[str, object]:
        return {
            "run_status": "failed",
            "error_details": {
                "reason_code": "DRAFT_REFERENCE_UNKNOWN",
                "reference_failure_category": "unknown_evidence_ref",
                "offending_reference_count": 2,
                "detail": "synthetic customer text; amount=249900",
            },
        }

    def escalated(_state: WorkflowState) -> dict[str, object]:
        return {"run_status": RunStatus.ESCALATED.value}

    handlers["run_rules"] = eligible_rules
    handlers["draft_proposal"] = failed_draft
    handlers["escalate"] = escalated
    runner = _runner(
        engine,
        PostgresWorkflowExecutor(
            prepared_test_database.database_url,
            handlers,
            max_workflow_steps=25,
        ),
    )
    workflow_logger = logging.getLogger("app.workflows.runner")
    logger_was_disabled = workflow_logger.disabled
    workflow_logger.disabled = False
    try:
        with caplog.at_level(logging.WARNING, logger="app.workflows.runner"):
            with Session(engine) as session:
                started = runner.start(
                    session,
                    customer_id=customer_id,
                    authenticated_user_id=user_id,
                    ticket_display_id=display_id,
                )
            future = runner._get_future(started.run.run_id)
            assert future is not None
            future.result(timeout=5)

        _ticket, run = _ticket_and_run(engine, _ticket_id, started.run.run_id)
        assert run.status == RunStatus.ESCALATED.value
        assert run.metrics is not None
        assert run.metrics["reason_code"] == "DRAFT_REFERENCE_UNKNOWN"
        assert run.metrics["reference_failure_category"] == "unknown_evidence_ref"
        assert run.metrics["offending_reference_count"] == 2
        failure_record = next(
            record
            for record in caplog.records
            if record.name == "app.workflows.runner"
            and record.getMessage().startswith(
                "Workflow run failed safely: class=AgentBaselineFailure "
                "node=draft_proposal code=DRAFT_REFERENCE_UNKNOWN "
                "reference_category=unknown_evidence_ref offending_reference_count=2"
            )
        )
        assert failure_record.exc_info is None
        assert "synthetic customer text" not in failure_record.getMessage()
        assert "249900" not in failure_record.getMessage()
        assert "synthetic customer text" not in str(run.metrics)
        assert "249900" not in str(run.metrics)
    finally:
        runner.close()
        workflow_logger.disabled = logger_was_disabled


def test_runner_resume_survives_executor_and_saver_recreation(
    prepared_test_database: MigrationControl,
) -> None:
    control = prepared_test_database
    ticket_id, customer_id, user_id, display_id = _new_ticket(control.engine, "91009")
    handlers = _checkpoint_handlers()
    first_runner = _runner(
        control.engine,
        PostgresWorkflowExecutor(control.database_url, handlers, 25),
    )
    try:
        with Session(control.engine) as session:
            paused = first_runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
            )
        assert paused.run.status is RunStatus.WAITING_FOR_CUSTOMER_INFO
    finally:
        first_runner.close()

    # A new executor and saver prove the thread id and interrupted state came from PostgreSQL.
    second_runner = _runner(
        control.engine,
        PostgresWorkflowExecutor(control.database_url, handlers, 25),
    )
    try:
        with Session(control.engine) as session:
            resumed = second_runner.resume(
                session,
                customer_id=customer_id,
                authenticated_user_id=user_id,
                ticket_display_id=display_id,
                run_id=paused.run.run_id,
                customer_reply="A synthetic detail",
            )
        ticket, run = _ticket_and_run(control.engine, ticket_id, paused.run.run_id)
        assert resumed.run.status is RunStatus.COMPLETED
        assert run.thread_id == str(paused.run.run_id)
        assert ticket.status == TicketStatus.NOT_ELIGIBLE.value
        with open_postgres_checkpointer(control.database_url) as saver:
            assert saver is not None
    finally:
        second_runner.close()
