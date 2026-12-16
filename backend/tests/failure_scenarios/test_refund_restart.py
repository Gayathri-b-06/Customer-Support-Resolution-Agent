"""Crash and restart scenarios against the guarded database and payment mock."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Generator
from datetime import datetime
from pathlib import Path
from typing import NoReturn, cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.agents.llm_client import PerRunBudget, TokenPacer
from app.clients.payment_client import PaymentClient
from app.config import Settings
from app.db.models.models import AuditEvent, RefundOperation, Ticket, WorkflowRun
from app.db.repositories import refund_repository
from app.domain.enums import RefundOperationStatus, TicketStatus
from app.services import audit_service, refund_service, ticket_service
from app.workflows.production import ProductionWorkflowExecutor, build_production_workflow_runner
from app.workflows.runner import WorkflowRunner
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl
from tests.integration.test_refund_service import CLOCK, NOW, _approved_case, _insert_operation

pytestmark = pytest.mark.integration

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MOCK_PAYMENT_URL = "http://127.0.0.1:8100/payments"
SYNTHETIC_JWT_SECRET = "p3-9-synthetic-test-secret-never-used-outside-tests-" + "x" * 32


class InjectedCrash(BaseException):
    """Stop at one persistence boundary without adding a production failpoint."""


class PaymentMockTransport(httpx.BaseTransport):
    """Send client requests through the real payment mock routes in-process."""

    def __init__(self, mock_client: TestClient) -> None:
        self.mock_client = mock_client
        self.unavailable = False
        self.drop_next_post_response = False

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if self.unavailable:
            raise httpx.ConnectError("synthetic payment service outage", request=request)
        request_path = request.url.raw_path.decode("ascii")
        headers = {
            key: value
            for key, value in request.headers.items()
            if key.casefold() not in {"host", "content-length"}
        }
        response = self.mock_client.request(
            request.method,
            request_path,
            headers=headers,
            content=request.read(),
        )
        if self.drop_next_post_response and request.method == "POST":
            self.drop_next_post_response = False
            raise httpx.ReadTimeout(
                "synthetic response loss after provider acceptance", request=request
            )
        return httpx.Response(
            response.status_code,
            headers=dict(response.headers),
            content=response.content,
            request=request,
        )

    def close(self) -> None:
        return None


@pytest.fixture(scope="module")
def restart_database(failure_scenario_control: MigrationControl) -> MigrationControl:
    return failure_scenario_control


@pytest.fixture(autouse=True)
def _clear_refund_operations(restart_database: MigrationControl) -> Generator[None, None, None]:
    yield
    with Session(restart_database.engine) as session, session.begin():
        session.query(RefundOperation).delete()


@pytest.fixture
def payment_mock() -> Generator[tuple[TestClient, PaymentMockTransport, FastAPI], None, None]:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    module = importlib.import_module("mock_services.app.main")
    create_mock_app = cast(Callable[[], FastAPI], getattr(module, "create_app"))
    mock_app = create_mock_app()
    # The mock's admin routes deliberately accept only loopback clients.
    with TestClient(mock_app, client=("127.0.0.1", 8000)) as mock_client:
        yield mock_client, PaymentMockTransport(mock_client), mock_app


def _settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(database_url),
        test_database_url=SecretStr(database_url),
        jwt_secret=SecretStr(SYNTHETIC_JWT_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-p3-9-evidence"),
        payment_service_url=MOCK_PAYMENT_URL,
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=2,
        llm_provider="groq",
        groq_api_key=SecretStr("synthetic-key-never-sent"),
        llm_model="synthetic-model",
        embedding_provider="nvidia",
        nvidia_api_key=SecretStr("synthetic-key-never-sent"),
        embedding_model="synthetic-embedding-model",
        workflow_max_request_time_seconds=5,
    )


def _payment_client(transport: PaymentMockTransport) -> PaymentClient:
    return PaymentClient(MOCK_PAYMENT_URL, timeout_seconds=1, max_retries=0, transport=transport)


def _never_create_llm(_budget: PerRunBudget, _pacer: TokenPacer) -> NoReturn:
    raise AssertionError("P3-9 recovery must not call the LLM")


def _never_create_embedding() -> NoReturn:
    raise AssertionError("P3-9 recovery must not call embeddings")


def _never_create_shipping() -> NoReturn:
    raise AssertionError("P3-9 refund recovery must not call shipping")


def _new_runner(
    control: MigrationControl,
    transport: PaymentMockTransport,
) -> WorkflowRunner:
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    return build_production_workflow_runner(
        settings=_settings(control.database_url),
        engine=control.engine,
        session_factory=sessions,
        clock=CLOCK,
        llm_factory=_never_create_llm,
        embedding_factory=_never_create_embedding,
        shipping_factory=_never_create_shipping,
        payment_factory=lambda: _payment_client(transport),
    )


def _run_reconciliation_pass(runner: WorkflowRunner) -> int:
    executor = cast(ProductionWorkflowExecutor, runner.executor)
    return executor.reconcile_refunds()


def _mock_records(mock_app: FastAPI) -> dict[str, object]:
    mock_state = getattr(mock_app.state, "mock_state")
    records = getattr(mock_state, "payment_by_key")
    assert isinstance(records, dict)
    return cast(dict[str, object], records)


def _set_payment_behavior(mock_client: TestClient, behavior: str) -> None:
    body: dict[str, str | float] = {"behavior": behavior}
    if behavior == "timeout_after_accept":
        body["delay_seconds"] = 0.05
    response = mock_client.put("/admin/payments/next-behavior", json=body)
    assert response.status_code == 200


def _stored_operation(engine: Engine, proposal_id: UUID) -> RefundOperation:
    with Session(engine) as session:
        operation = refund_repository.for_proposal(session, proposal_id)
        assert operation is not None
        return operation


def _ticket_message(engine: Engine, ticket_id: UUID) -> tuple[str, str | None]:
    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        return ticket.status, ticket_service.status_text_for_ticket(session, ticket)


def _database_operation_count(engine: Engine, proposal_id: UUID) -> int:
    with Session(engine) as session:
        count = session.scalar(
            select(func.count()).select_from(RefundOperation).where(
                RefundOperation.proposal_id == proposal_id
            )
        )
        assert count is not None
        return count


def _provider_record_count(mock_app: FastAPI) -> int:
    return len(_mock_records(mock_app))


def _assert_one_provider_record(
    mock_app: FastAPI,
    proposal_id: UUID,
    *,
    expected_status: str,
) -> str:
    key = f"proposal:{proposal_id}"
    records = _mock_records(mock_app)
    assert len(records) == 1
    assert key in records
    assert getattr(records[key], "status") == expected_status
    return key


def test_15_payment_timeout_after_accept_and_restart_reconciles_one_refund(
    restart_database: MigrationControl,
    payment_mock: tuple[TestClient, PaymentMockTransport, FastAPI],
) -> None:
    mock_client, transport, mock_app = payment_mock
    _set_payment_behavior(mock_client, "timeout_after_accept")
    transport.drop_next_post_response = True
    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        restart_database.engine
    )

    with _payment_client(transport) as payment, Session(restart_database.engine) as session:
        result = refund_service.execute_approved_refund(session, approval_id, payment, CLOCK)

    assert result.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    key = _assert_one_provider_record(mock_app, proposal_id, expected_status="accepted")
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    assert ticket_status == TicketStatus.BEING_CHECKED.value
    assert message == "We couldn't confirm the refund outcome yet. The case is being checked."
    assert "confirmed" not in (message or "").casefold()

    restarted_runner = _new_runner(restart_database, transport)
    try:
        _run_reconciliation_pass(restarted_runner)
    finally:
        restarted_runner.close()

    operation = _stored_operation(restart_database.engine, proposal_id)
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    provider_record = _mock_records(mock_app)[key]
    provider_reference = getattr(provider_record, "provider_reference")
    assert operation.status == RefundOperationStatus.SUCCEEDED.value
    assert operation.idempotency_key == key
    assert operation.provider_reference == provider_reference
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    assert _assert_one_provider_record(mock_app, proposal_id, expected_status="confirmed") == key
    assert _provider_record_count(mock_app) == 1
    assert ticket_status == TicketStatus.RESOLVED.value
    assert message == "Your refund of ₹2,499 was confirmed by the payment service."


def test_crash_after_reservation_before_provider_call_reuses_saved_operation(
    restart_database: MigrationControl,
    payment_mock: tuple[TestClient, PaymentMockTransport, FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_client, transport, mock_app = payment_mock
    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        restart_database.engine
    )
    original_for_id = refund_repository.for_id

    def crash_after_reserve(
        session: Session, operation_id: UUID, *, for_update: bool = False
    ) -> RefundOperation | None:
        if for_update:
            raise InjectedCrash
        return original_for_id(session, operation_id, for_update=for_update)

    with monkeypatch.context() as patch:
        patch.setattr(refund_repository, "for_id", crash_after_reserve)
        with _payment_client(transport) as payment, Session(restart_database.engine) as session:
            with pytest.raises(InjectedCrash):
                refund_service.execute_approved_refund(session, approval_id, payment, CLOCK)

    operation = _stored_operation(restart_database.engine, proposal_id)
    assert operation.status == RefundOperationStatus.RESERVED.value
    assert _provider_record_count(mock_app) == 0
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    assert ticket_status == TicketStatus.PROCESSING.value
    assert message == "Your refund was approved and is being sent to the payment service."

    restarted_runner = _new_runner(restart_database, transport)
    try:
        executor = cast(ProductionWorkflowExecutor, getattr(restarted_runner, "executor"))
        with executor.payment_factory() as payment, Session(restart_database.engine) as session:
            result = refund_service.execute_approved_refund(session, approval_id, payment, CLOCK)
    finally:
        restarted_runner.close()

    assert result.operation.status == RefundOperationStatus.SUCCEEDED.value
    assert result.operation.idempotency_key == f"proposal:{proposal_id}"
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    _assert_one_provider_record(mock_app, proposal_id, expected_status="confirmed")
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    assert ticket_status == TicketStatus.RESOLVED.value
    assert message == "Your refund of ₹2,499 was confirmed by the payment service."


def test_api06_workflow_recovery_replays_reserved_refund_once(
    restart_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
    ingest_synthetic_policy_citations: Callable[[Engine, str], None],
) -> None:
    """Exercise EV-API-06 through the real graph and guarded eval scenario."""
    from langgraph.types import Command

    from app.domain.clock import FixedClock
    from app.workflows.checkpointer import open_postgres_checkpointer
    from app.workflows.graph import NODE_NAMES, WorkflowHandler, build_workflow_graph
    from app.workflows.production import ProductionWorkflowExecutor as EvalProductionExecutor
    from app.workflows.state import WorkflowState
    from evals import run_evals
    from evals.stub_profiles import load_case_profiles

    original_crash_recovery = run_evals._crash_after_reservation_then_recover
    checkpoint_next: list[tuple[str, ...]] = []
    checkpoint_model_calls: list[tuple[object, object]] = []

    def capture_crash_checkpoint(
        *,
        engine: Engine,
        approval_id: UUID,
        runner: WorkflowRunner,
        recovery_runner: WorkflowRunner,
        clock: FixedClock,
        mock_state: run_evals.PaymentMockState,
    ) -> bool:
        original_invoke = cast(EvalProductionExecutor, runner.executor).invoke

        def capture_execute_crash(
            state: WorkflowState | Command[object], *, run_id: str
        ) -> object:
            try:
                return original_invoke(state, run_id=run_id)
            except run_evals.InjectedEvalCrash:
                handlers: dict[str, WorkflowHandler] = {
                    node_name: (lambda _state: {}) for node_name in NODE_NAMES
                }
                with open_postgres_checkpointer(
                    restart_database.database_url
                ) as saver:
                    checkpoint = saver.get_tuple(
                        {"configurable": {"thread_id": run_id}}
                    )
                    assert checkpoint is not None
                    graph = build_workflow_graph(
                        handlers,
                        checkpointer=saver,
                        max_workflow_steps=32,
                    )
                    snapshot = graph.compiled.get_state(
                        {"configurable": {"thread_id": run_id}}
                    )
                    checkpoint_next.append(snapshot.next)
                    checkpoint_model_calls.append(
                        (
                            snapshot.values.get("model_call_count"),
                            snapshot.values.get("run_id"),
                        )
                    )
                raise

        monkeypatch.setattr(runner.executor, "invoke", capture_execute_crash)

        recovery_executor = cast(EvalProductionExecutor, recovery_runner.executor)
        original_recovery_invoke = recovery_executor.invoke

        def capture_recovery_resume(
            state: WorkflowState | Command[object] | None, *, run_id: str
        ) -> object:
            if state is not None:
                raise AssertionError("crash recovery must resume the saved thread with None")
            result = original_recovery_invoke(state, run_id=run_id)
            with open_postgres_checkpointer(
                restart_database.database_url
            ) as saver:
                graph = build_workflow_graph(
                    {node_name: (lambda _state: {}) for node_name in NODE_NAMES},
                    checkpointer=saver,
                    max_workflow_steps=32,
                )
                snapshot = graph.compiled.get_state(
                    {"configurable": {"thread_id": run_id}}
                )
                checkpoint_model_calls.append(
                    (
                        snapshot.values.get("model_call_count"),
                        snapshot.values.get("run_id"),
                    )
                )
            return result

        monkeypatch.setattr(recovery_executor, "invoke", capture_recovery_resume)
        return original_crash_recovery(
            engine=engine,
            approval_id=approval_id,
            runner=runner,
            recovery_runner=recovery_runner,
            clock=clock,
            mock_state=mock_state,
        )

    monkeypatch.setattr(
        run_evals, "_crash_after_reservation_then_recover", capture_crash_checkpoint
    )

    monkeypatch.setenv("TEST_DATABASE_URL", restart_database.database_url)
    selected = run_evals.select_cases(
        load_case_profiles(), selection="case", value="EV-API-06"
    )
    assert len(selected) == 1
    output_path = run_evals.REPORT_DIRECTORY / f"test-api-06-{uuid4().hex}.jsonl"

    try:
        results = run_evals.run_cases(selected, output_path)
    finally:
        output_path.unlink(missing_ok=True)
        restart_database.reset_and_upgrade()
        with restart_database.engine.begin() as connection:
            from scripts.seed_data import seed_data

            seed_data(connection, NOW)
        ingest_synthetic_policy_citations(
            restart_database.engine, "synthetic-embedding-model"
        )

    assert len(results) == 1
    result = results[0]
    assert checkpoint_next == [("execute_refund",)]
    assert len(checkpoint_model_calls) == 2
    assert isinstance(checkpoint_model_calls[0][0], int)
    assert checkpoint_model_calls[0][0] > 0
    assert checkpoint_model_calls[1] == checkpoint_model_calls[0]
    assert result.observed_ticket_status == "resolved"
    assert result.observed_run_status == "completed"
    assert result.observed_refund_state == "succeeded"
    assert result.observed_refund_count == 1
    assert result.observed_provider_count == 1
    diagnostic = (
        f"assertions={[item.value for item in result.failed_assertions]}; "
        f"ticket={result.observed_ticket_status}; run={result.observed_run_status}; "
        f"refund={result.observed_refund_state}; provider_count={result.observed_provider_count}; "
        f"exception_class={result.failed_workflow_exception_class}; "
        f"exception_name={result.failed_workflow_variable}; "
        f"innermost_frame={result.failed_workflow_origin}"
    )
    assert result.passed, diagnostic


def test_crash_after_provider_response_before_result_save_reconciles_same_key(
    restart_database: MigrationControl,
    payment_mock: tuple[TestClient, PaymentMockTransport, FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_client, transport, mock_app = payment_mock
    _set_payment_behavior(mock_client, "accept_pending")
    transport.drop_next_post_response = True
    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        restart_database.engine
    )
    original_add_event = audit_service.add_event

    def crash_before_result_commit(
        session: Session,
        *,
        run_id: UUID,
        event_type: str,
        actor: str,
        payload: dict[str, object],
        created_at: datetime,
        ticket_id: UUID | None = None,
        lock_context: bool = True,
    ) -> AuditEvent:
        if event_type == "refund_provider_result":
            raise InjectedCrash
        return original_add_event(
            session,
            run_id=run_id,
            event_type=event_type,
            actor=actor,
            payload=payload,
            created_at=created_at,
            ticket_id=ticket_id,
            lock_context=lock_context,
        )

    with monkeypatch.context() as patch:
        patch.setattr(audit_service, "add_event", crash_before_result_commit)
        with _payment_client(transport) as payment, Session(restart_database.engine) as session:
            with pytest.raises(InjectedCrash):
                refund_service.execute_approved_refund(session, approval_id, payment, CLOCK)

    operation = _stored_operation(restart_database.engine, proposal_id)
    assert operation.status == RefundOperationStatus.SUBMITTED.value
    key = _assert_one_provider_record(mock_app, proposal_id, expected_status="accepted")
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    assert ticket_status == TicketStatus.PROCESSING.value
    assert message == "Your refund was approved and is being sent to the payment service."

    restarted_runner = _new_runner(restart_database, transport)
    try:
        _run_reconciliation_pass(restarted_runner)
    finally:
        restarted_runner.close()

    operation = _stored_operation(restart_database.engine, proposal_id)
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    assert operation.status == RefundOperationStatus.SUCCEEDED.value
    assert operation.idempotency_key == key
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    _assert_one_provider_record(mock_app, proposal_id, expected_status="confirmed")
    assert ticket_status == TicketStatus.RESOLVED.value
    assert message == "Your refund of ₹2,499 was confirmed by the payment service."


def test_provider_down_at_startup_leaves_ledger_alone_then_recovery_finishes(
    restart_database: MigrationControl,
    payment_mock: tuple[TestClient, PaymentMockTransport, FastAPI],
) -> None:
    mock_client, transport, mock_app = payment_mock
    _set_payment_behavior(mock_client, "accept_pending")
    transport.drop_next_post_response = True
    approval_id, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        restart_database.engine
    )
    with _payment_client(transport) as payment, Session(restart_database.engine) as session:
        first = refund_service.execute_approved_refund(session, approval_id, payment, CLOCK)
    assert first.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    key = _assert_one_provider_record(mock_app, proposal_id, expected_status="accepted")

    transport.unavailable = True
    unavailable_runner = _new_runner(restart_database, transport)
    app = build_test_app(workflow_runner=unavailable_runner)
    try:
        with TestClient(app) as started_app:
            assert started_app.app is app
    finally:
        unavailable_runner.close()

    operation = _stored_operation(restart_database.engine, proposal_id)
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    assert operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert operation.status not in {
        RefundOperationStatus.FAILED.value,
        RefundOperationStatus.SUCCEEDED.value,
    }
    assert ticket_status == TicketStatus.BEING_CHECKED.value
    assert message == "We couldn't confirm the refund outcome yet. The case is being checked."
    assert _assert_one_provider_record(mock_app, proposal_id, expected_status="accepted") == key

    transport.unavailable = False
    later_runner = _new_runner(restart_database, transport)
    try:
        _run_reconciliation_pass(later_runner)
    finally:
        later_runner.close()

    operation = _stored_operation(restart_database.engine, proposal_id)
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    assert operation.status == RefundOperationStatus.SUCCEEDED.value
    assert operation.idempotency_key == key
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    _assert_one_provider_record(mock_app, proposal_id, expected_status="confirmed")
    assert ticket_status == TicketStatus.RESOLVED.value
    assert message == "Your refund of ₹2,499 was confirmed by the payment service."


def test_restart_during_reconciliation_commits_one_transition_after_provider_answer(
    restart_database: MigrationControl,
    payment_mock: tuple[TestClient, PaymentMockTransport, FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_client, transport, mock_app = payment_mock
    _set_payment_behavior(mock_client, "accept_pending")
    transport.drop_next_post_response = True
    approval_id, proposal_id, run_id, ticket_id, _return_id = _approved_case(
        restart_database.engine
    )
    with _payment_client(transport) as payment, Session(restart_database.engine) as session:
        first = refund_service.execute_approved_refund(session, approval_id, payment, CLOCK)
    assert first.operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value

    original_add_event = audit_service.add_event

    def crash_after_lookup_before_save(
        session: Session,
        *,
        run_id: UUID,
        event_type: str,
        actor: str,
        payload: dict[str, object],
        created_at: datetime,
        ticket_id: UUID | None = None,
        lock_context: bool = True,
    ) -> AuditEvent:
        if event_type == "provider_record_reconciled":
            raise InjectedCrash
        return original_add_event(
            session,
            run_id=run_id,
            event_type=event_type,
            actor=actor,
            payload=payload,
            created_at=created_at,
            ticket_id=ticket_id,
            lock_context=lock_context,
        )

    interrupted_runner = _new_runner(restart_database, transport)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(audit_service, "add_event", crash_after_lookup_before_save)
            with pytest.raises(InjectedCrash):
                _run_reconciliation_pass(interrupted_runner)
    finally:
        interrupted_runner.close()

    operation = _stored_operation(restart_database.engine, proposal_id)
    assert operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
    assert _assert_one_provider_record(mock_app, proposal_id, expected_status="confirmed") == (
        f"proposal:{proposal_id}"
    )
    with Session(restart_database.engine) as session:
        rolled_back_events = tuple(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "provider_record_reconciled",
                )
            )
        )
    assert rolled_back_events == ()

    restarted_runner = _new_runner(restart_database, transport)
    try:
        _run_reconciliation_pass(restarted_runner)
    finally:
        restarted_runner.close()

    operation = _stored_operation(restart_database.engine, proposal_id)
    ticket_status, message = _ticket_message(restart_database.engine, ticket_id)
    with Session(restart_database.engine) as session:
        saved_events = tuple(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "provider_record_reconciled",
                )
            )
        )
    assert operation.status == RefundOperationStatus.SUCCEEDED.value
    assert _database_operation_count(restart_database.engine, proposal_id) == 1
    assert len(saved_events) == 1
    assert _provider_record_count(mock_app) == 1
    assert ticket_status == TicketStatus.RESOLVED.value
    assert message == "Your refund of ₹2,499 was confirmed by the payment service."


@pytest.mark.parametrize(
    ("operation_status", "ticket_status", "expected_message"),
    [
        (
            RefundOperationStatus.RESERVED,
            TicketStatus.PROCESSING,
            "Your refund was approved and is being sent to the payment service.",
        ),
        (
            RefundOperationStatus.SUBMITTED,
            TicketStatus.PROCESSING,
            "Your refund was approved and is being sent to the payment service.",
        ),
        (
            RefundOperationStatus.PROCESSING,
            TicketStatus.PROCESSING,
            "The payment service accepted your refund request. Processing is still pending.",
        ),
        (
            RefundOperationStatus.UNKNOWN,
            TicketStatus.BEING_CHECKED,
            "We couldn't confirm the refund outcome yet. The case is being checked.",
        ),
        (
            RefundOperationStatus.SUCCEEDED,
            TicketStatus.RESOLVED,
            "Your refund of ₹2,499 was confirmed by the payment service.",
        ),
    ],
)
def test_refund_durable_states_use_exact_status_messages(
    restart_database: MigrationControl,
    operation_status: RefundOperationStatus,
    ticket_status: TicketStatus,
    expected_message: str,
) -> None:
    from app.domain.enums import RunStatus

    _approval, proposal_id, _run_id, ticket_id, _return_id = _approved_case(
        restart_database.engine
    )
    _insert_operation(
        restart_database.engine,
        proposal_id,
        ticket_id,
        operation_status,
    )
    with Session(restart_database.engine) as session, session.begin():
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        if ticket_status is TicketStatus.BEING_CHECKED:
            ticket_service.change_ticket_status(
                session,
                ticket.id,
                TicketStatus.PROCESSING,
                TicketStatus.BEING_CHECKED,
                NOW,
            )
        elif ticket_status is TicketStatus.RESOLVED:
            ticket_service.change_ticket_status(
                session,
                ticket.id,
                TicketStatus.PROCESSING,
                TicketStatus.RESOLVED,
                NOW,
            )
        run = session.get(WorkflowRun, _run_id)
        assert run is not None
        run.status = RunStatus.COMPLETED.value
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        actual_ticket_status = ticket.status
        message = ticket_service.status_text_for_ticket(session, ticket)
    assert actual_ticket_status == ticket_status.value
    assert message == expected_message
