"""Guarded end-to-end checks for the Phase 3 refund demos."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Generator, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_app_settings, get_clock, get_db_session
from app.clients.payment_client import PaymentClient
from app.config import Settings
from app.db.models.models import (
    ActionProposal,
    Approval,
    Customer,
    Message,
    RefundOperation,
    Ticket,
    User,
    WorkflowRun,
)
from app.domain.clock import FixedClock
from app.domain.enums import (
    ComplaintCategory,
    ReasonCode,
    RefundOperationStatus,
    RunStatus,
    TicketStatus,
)
from app.domain.status_messages import customer_status_message, eligibility_status_detail
from app.services import ticket_service
from app.services.health_service import DependencyHealth
from app.services.reviewer_service import list_review_queue
from app.workflows.production import build_production_workflow_runner
from app.workflows.runner import WorkflowRunner
from scripts.ingest_policies import ingest_policies_with_embeddings, load_policy_documents
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl
from tests.integration.test_phase2_exit import (
    Phase2EmbeddingStub,
    Phase2ShippingStub,
    ScenarioWorkflowLLM,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)
PROJECT_ROOT = Path(__file__).resolve().parents[3]
PAYMENT_URL = "http://127.0.0.1:8100/payments"
ANANYA_EMAIL = "ananya.customer@example.test"
ANANYA_PASSWORD = "FakeCustomerOne!2026"
BHARAT_EMAIL = "bharat.customer@example.test"
BHARAT_PASSWORD = "FakeCustomerTwo!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"


@dataclass(frozen=True)
class ExitContext:
    control: MigrationControl
    settings: Settings


class MockPaymentTransport(httpx.BaseTransport):
    """Forward client calls to the local mock, with deterministic test gates."""

    def __init__(self, mock_client: TestClient) -> None:
        self.mock_client = mock_client
        self.before_post: tuple[Event, Event] | None = None
        self.drop_post_response = False
        self.request_count = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.request_count += 1
        if request.method == "POST" and self.before_post is not None:
            entered, release = self.before_post
            self.before_post = None
            entered.set()
            if not release.wait(timeout=20):
                raise TimeoutError("test payment gate was not released")

        response = self.mock_client.request(
            request.method,
            request.url.raw_path.decode("ascii"),
            headers={
                key: value
                for key, value in request.headers.items()
                if key.casefold() not in {"host", "content-length"}
            },
            content=request.read(),
        )
        if request.method == "POST" and self.drop_post_response:
            self.drop_post_response = False
            raise httpx.ReadTimeout("synthetic response loss", request=request)
        return httpx.Response(
            response.status_code,
            headers=dict(response.headers),
            content=response.content,
            request=request,
        )

    def close(self) -> None:
        return None


@pytest.fixture(scope="module")
def exit_context(migration_control: MigrationControl) -> Generator[ExitContext, None, None]:
    control = migration_control
    control.reset_and_upgrade()
    with control.engine.begin() as connection:
        seed_data(connection, NOW)
    ingestion = ingest_policies_with_embeddings(
        control.engine, Phase2EmbeddingStub(), load_policy_documents()
    )
    assert ingestion.chunks_saved > 0
    assert ingestion.chunks_embedded == ingestion.chunks_saved
    yield ExitContext(control, _settings(control.database_url))


@pytest.fixture
def payment_mock() -> Generator[tuple[TestClient, MockPaymentTransport, FastAPI], None, None]:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    module = importlib.import_module("mock_services.app.main")
    create_mock_app = cast(Callable[[], FastAPI], getattr(module, "create_app"))
    mock_app = create_mock_app()
    with TestClient(mock_app, client=("127.0.0.1", 8000)) as mock_client:
        yield mock_client, MockPaymentTransport(mock_client), mock_app


def test_demo_a_approved_refund_moves_through_reviewer_tabs_and_completes(
    exit_context: ExitContext,
    payment_mock: tuple[TestClient, MockPaymentTransport, FastAPI],
) -> None:
    mock_client, transport, mock_app = payment_mock
    runner = _new_runner(exit_context, transport, ComplaintCategory.REFUND_REQUEST)
    app = _test_app(exit_context, runner)
    owner_client = TestClient(app, raise_server_exceptions=False)
    reviewer_client = TestClient(app, raise_server_exceptions=False)
    try:
        _login(owner_client, ANANYA_EMAIL, ANANYA_PASSWORD)
        marker = "SYNTHETIC-DEMO-A-CUSTOMER-TEXT"
        created = owner_client.post(
            "/tickets",
            json={"category": "refund_request", "order_id": "ORD102", "message": marker},
        )
        assert created.status_code == 201
        run_id = UUID(created.json()["run_id"])
        ticket_display_id = created.json()["display_id"]
        assert created.json()["run_status"] == RunStatus.WAITING_FOR_APPROVAL.value
        ticket, run, approval = _load_demo_records(exit_context.control.engine, ticket_display_id)
        assert run.id == run_id
        assert run.status == RunStatus.WAITING_FOR_APPROVAL.value
        assert ticket.status == TicketStatus.AWAITING_REVIEW.value
        _assert_timeline_is_redacted(owner_client, run_id, marker)

        _login(reviewer_client, REVIEWER_EMAIL, REVIEWER_PASSWORD)
        _assert_exactly_one_queue_tab(exit_context.control.engine, ticket_display_id, "pending")
        transport.before_post = (Event(), Event())
        entered, release = transport.before_post
        with ThreadPoolExecutor(max_workers=1) as pool:
            approval_future = pool.submit(
                reviewer_client.post,
                f"/approvals/{approval.id}/decision",
                json={"decision": "approve"},
            )
            assert entered.wait(timeout=20), "refund call did not reach the provider boundary"
            try:
                with Session(exit_context.control.engine) as session:
                    current_ticket = session.get(Ticket, ticket.id)
                    current_run = session.get(WorkflowRun, run_id)
                    operation = session.scalar(
                        select(RefundOperation).where(
                            RefundOperation.proposal_id == approval.proposal_id
                        )
                    )
                    assert current_ticket is not None and current_run is not None
                    assert operation is not None
                    assert operation.status in {
                        RefundOperationStatus.RESERVED.value,
                        RefundOperationStatus.SUBMITTED.value,
                    }
                    assert current_ticket.status == TicketStatus.PROCESSING.value
                    assert current_run.status == RunStatus.RUNNING.value
                    pending_text = customer_status_message(
                        TicketStatus.PROCESSING, RefundOperationStatus(operation.status)
                    )
                    assert (
                        ticket_service.status_text_for_ticket(session, current_ticket)
                        == pending_text
                    )
                    assert "being sent" in pending_text or "pending" in pending_text
                    assert "completed" not in pending_text.casefold()
                    assert "confirmed" not in pending_text.casefold()
                assert _provider_records(mock_app) == {}
                _assert_exactly_one_queue_tab(
                    exit_context.control.engine, ticket_display_id, "in_progress"
                )
            finally:
                release.set()
            decision_response = approval_future.result(timeout=30)
        assert decision_response.status_code == 200
        with Session(exit_context.control.engine) as session:
            final_ticket = session.get(Ticket, ticket.id)
            final_run = session.get(WorkflowRun, run_id)
            operation = session.scalar(
                select(RefundOperation).where(RefundOperation.proposal_id == approval.proposal_id)
            )
            assert final_ticket is not None and final_run is not None and operation is not None
            assert operation.status == RefundOperationStatus.SUCCEEDED.value
            assert final_ticket.status == TicketStatus.RESOLVED.value
            assert final_run.status == RunStatus.COMPLETED.value
            succeeded_text = customer_status_message(
                TicketStatus.RESOLVED,
                RefundOperationStatus.SUCCEEDED,
                amount_paise=operation.amount_minor,
            )
            assert ticket_service.status_text_for_ticket(session, final_ticket) == succeeded_text
        assert len(_provider_records(mock_app)) == 1
        _assert_exactly_one_queue_tab(exit_context.control.engine, ticket_display_id, "completed")
        _assert_timeline_is_redacted(reviewer_client, run_id, marker)

        _logout(reviewer_client)
        _login(reviewer_client, BHARAT_EMAIL, BHARAT_PASSWORD)
        foreign_checks = (
            (f"/runs/{run_id}", f"/runs/{uuid4()}"),
            (f"/runs/{run_id}/events", f"/runs/{uuid4()}/events"),
            (f"/tickets/{ticket_display_id}/messages", "/tickets/TKT-P3-11-MISSING/messages"),
        )
        for owned_path, missing_path in foreign_checks:
            denied = reviewer_client.get(owned_path)
            missing = reviewer_client.get(missing_path)
            assert denied.status_code == missing.status_code == 404
            assert denied.content == missing.content
            assert _stable_headers(denied.headers) == _stable_headers(missing.headers)
    finally:
        release_if_set = locals().get("release")
        if isinstance(release_if_set, Event):
            release_if_set.set()
        owner_client.close()
        reviewer_client.close()
        runner.close()


def test_demo_b_ineligible_request_has_no_financial_action_and_redacted_timeline(
    exit_context: ExitContext,
    payment_mock: tuple[TestClient, MockPaymentTransport, FastAPI],
) -> None:
    mock_client, transport, mock_app = payment_mock
    del mock_client
    runner = _new_runner(exit_context, transport, ComplaintCategory.REFUND_REQUEST)
    app = _test_app(exit_context, runner)
    client = TestClient(app, raise_server_exceptions=False)
    marker = "SYNTHETIC-DEMO-B-CUSTOMER-TEXT"
    try:
        _insert_customer_message(exit_context.control.engine, "TKT-103", marker)
        run_id = _start_run(exit_context.control.engine, runner, "TKT-103")
        ticket, run = _load_ticket_run(exit_context.control.engine, "TKT-103", run_id)
        assert run.status == RunStatus.COMPLETED.value
        assert ticket.status == TicketStatus.NOT_ELIGIBLE.value
        expected_text = customer_status_message(
            TicketStatus.NOT_ELIGIBLE,
            detail=eligibility_status_detail(ReasonCode.RETURN_WINDOW_EXPIRED),
        )
        with Session(exit_context.control.engine) as session:
            status_card = session.scalar(
                select(Message)
                .join(Ticket, Ticket.id == Message.ticket_id)
                .where(Ticket.display_id == "TKT-103", Message.card_type == "status_card")
            )
            assert status_card is not None and status_card.card_payload is not None
            assert status_card.card_payload["status_text"] == expected_text
            current_ticket = session.get(Ticket, ticket.id)
            assert current_ticket is not None
            assert current_ticket.status == TicketStatus.NOT_ELIGIBLE.value
            assert (
                session.scalar(
                    select(RefundOperation.id).where(RefundOperation.order_id == ticket.order_id)
                )
                is None
            )
        assert _provider_records(mock_app) == {}
        _login(client, ANANYA_EMAIL, ANANYA_PASSWORD)
        _assert_timeline_is_redacted(client, run_id, marker)
    finally:
        client.close()
        runner.close()


def test_demo_c_timeout_restart_reconciles_to_one_provider_refund(
    exit_context: ExitContext,
    payment_mock: tuple[TestClient, MockPaymentTransport, FastAPI],
) -> None:
    mock_client, transport, mock_app = payment_mock
    _configure_payment_behavior(mock_client, "accept_pending")
    transport.drop_post_response = True
    first_runner = _new_runner(exit_context, transport, ComplaintCategory.REFUND_REQUEST)
    marker = "SYNTHETIC-DEMO-C-CUSTOMER-TEXT"
    recovery_runner: WorkflowRunner | None = None
    try:
        ticket_display_id = "TKT-117"
        _insert_customer_message(exit_context.control.engine, ticket_display_id, marker)
        run_id = _start_run(exit_context.control.engine, first_runner, ticket_display_id)
        ticket, run = _load_ticket_run(exit_context.control.engine, ticket_display_id, run_id)
        assert run.status == RunStatus.WAITING_FOR_APPROVAL.value, run.metrics
        approval = _load_approval(exit_context.control.engine, run_id)
        assert ticket.status == TicketStatus.AWAITING_REVIEW.value

        decision_app = _test_app(exit_context, first_runner)
        with TestClient(decision_app, raise_server_exceptions=False) as decision_client:
            _login(decision_client, REVIEWER_EMAIL, REVIEWER_PASSWORD)
            decision = decision_client.post(
                f"/approvals/{approval.id}/decision", json={"decision": "approve"}
            )
            assert decision.status_code == 200

        ticket, run, operation = _load_run_operation(
            exit_context.control.engine, ticket_display_id, run_id
        )
        assert operation.status == RefundOperationStatus.PENDING_RECONCILIATION.value
        assert ticket.status == TicketStatus.BEING_CHECKED.value
        assert run.status == RunStatus.AWAITING_RECONCILIATION.value, run.metrics
        with Session(exit_context.control.engine) as session:
            current_ticket = session.get(Ticket, ticket.id)
            assert current_ticket is not None
            pending_text = customer_status_message(
                TicketStatus.BEING_CHECKED,
                RefundOperationStatus.PENDING_RECONCILIATION,
            )
            assert ticket_service.status_text_for_ticket(session, current_ticket) == pending_text
            assert "being checked" in pending_text
            assert "completed" not in pending_text.casefold()
        assert len(_provider_records(mock_app)) == 1
        first_runner.close()

        recovery_runner = _new_runner(exit_context, transport, ComplaintCategory.REFUND_REQUEST)
        restarted_app = _test_app(exit_context, recovery_runner)
        with TestClient(restarted_app, raise_server_exceptions=False) as recovery_client:
            # Entering a fresh app runs startup recovery against the same guarded database.
            assert recovery_client.get("/health").status_code == 200
        ticket, run, operation = _load_run_operation(
            exit_context.control.engine, ticket_display_id, run_id
        )
        assert operation.status == RefundOperationStatus.SUCCEEDED.value
        assert ticket.status == TicketStatus.RESOLVED.value
        assert run.status == RunStatus.COMPLETED.value
        with Session(exit_context.control.engine) as session:
            current_ticket = session.get(Ticket, ticket.id)
            assert current_ticket is not None
            succeeded_text = customer_status_message(
                TicketStatus.RESOLVED,
                RefundOperationStatus.SUCCEEDED,
                amount_paise=operation.amount_minor,
            )
            assert ticket_service.status_text_for_ticket(session, current_ticket) == succeeded_text
        assert len(_provider_records(mock_app)) == 1

        event_app = _test_app(exit_context, recovery_runner)
        with TestClient(event_app, raise_server_exceptions=False) as owner_client:
            _login(owner_client, BHARAT_EMAIL, BHARAT_PASSWORD)
            _assert_timeline_is_redacted(owner_client, run_id, marker)
    finally:
        first_runner.close()
        if recovery_runner is not None:
            recovery_runner.close()


def _settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(database_url),
        test_database_url=SecretStr(database_url),
        jwt_secret=SecretStr("p3-11-fake-test-secret-never-used-outside-tests-" + "x" * 32),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-p3-11-evidence"),
        payment_service_url=PAYMENT_URL,
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
        llm_provider="groq",
        groq_api_key=SecretStr("synthetic-key-never-sent"),
        llm_model="synthetic-phase3-model",
        embedding_provider="nvidia",
        nvidia_api_key=SecretStr("synthetic-key-never-sent"),
        embedding_model=Phase2EmbeddingStub.model,
        workflow_max_request_time_seconds=20,
    )


def _new_runner(
    context: ExitContext,
    transport: MockPaymentTransport,
    category: ComplaintCategory,
) -> WorkflowRunner:
    sessions = sessionmaker(bind=context.control.engine, expire_on_commit=False)
    return build_production_workflow_runner(
        settings=context.settings,
        engine=context.control.engine,
        session_factory=sessions,
        clock=CLOCK,
        llm_factory=lambda budget, pacer: ScenarioWorkflowLLM(budget, pacer, category),
        embedding_factory=Phase2EmbeddingStub,
        shipping_factory=Phase2ShippingStub,
        payment_factory=lambda: PaymentClient(
            PAYMENT_URL, timeout_seconds=2, max_retries=0, transport=transport
        ),
    )


def _test_app(context: ExitContext, runner: WorkflowRunner) -> FastAPI:
    app = build_test_app(health_checker=_test_health, workflow_runner=runner)

    def override_session() -> Generator[Session, None, None]:
        with Session(context.control.engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: context.settings
    app.dependency_overrides[get_clock] = lambda: CLOCK
    return app


async def _test_health() -> DependencyHealth:
    return DependencyHealth(database="ok", mock_service="ok")


def _login(client: TestClient, email: str, password: str) -> None:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200


def _logout(client: TestClient) -> None:
    response = client.post("/auth/logout")
    assert response.status_code == 204


def _configure_payment_behavior(client: TestClient, behavior: str) -> None:
    response = client.put("/admin/payments/next-behavior", json={"behavior": behavior})
    assert response.status_code == 200


def _provider_records(mock_app: FastAPI) -> dict[str, object]:
    state = getattr(mock_app.state, "mock_state")
    records = getattr(state, "payment_by_key")
    assert isinstance(records, dict)
    return cast(dict[str, object], records)


def _load_demo_records(
    engine: Engine, ticket_display_id: str
) -> tuple[Ticket, WorkflowRun, Approval]:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        assert ticket is not None
        run = session.scalar(select(WorkflowRun).where(WorkflowRun.ticket_id == ticket.id))
        assert run is not None
        proposal = session.scalar(select(ActionProposal).where(ActionProposal.run_id == run.id))
        assert proposal is not None
        approval = session.scalar(select(Approval).where(Approval.proposal_id == proposal.id))
        assert run is not None and approval is not None
        return ticket, run, approval


def _load_approval(engine: Engine, run_id: UUID) -> Approval:
    with Session(engine) as session:
        proposal = session.scalar(select(ActionProposal).where(ActionProposal.run_id == run_id))
        assert proposal is not None
        approval = session.scalar(select(Approval).where(Approval.proposal_id == proposal.id))
        assert approval is not None
        return approval


def _start_run(engine: Engine, runner: WorkflowRunner, ticket_display_id: str) -> UUID:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        assert ticket is not None
        customer = session.get(Customer, ticket.customer_id)
        assert customer is not None
        user = session.get(User, customer.user_id)
        assert user is not None
        result = runner.start(
            session,
            customer_id=customer.id,
            authenticated_user_id=user.id,
            ticket_display_id=ticket_display_id,
        )
        assert result.completed_within_request, (result.run.status.value, result.run.metrics)
        return result.run.run_id


def _insert_customer_message(engine: Engine, ticket_display_id: str, body: str) -> None:
    with Session(engine) as session, session.begin():
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        assert ticket is not None
        session.add(
            Message(
                ticket_id=ticket.id,
                sender_role="customer",
                body=body,
                created_at=NOW,
            )
        )


def _load_ticket_run(
    engine: Engine, ticket_display_id: str, run_id: UUID
) -> tuple[Ticket, WorkflowRun]:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        run = session.get(WorkflowRun, run_id)
        assert ticket is not None and run is not None
        return ticket, run


def _load_run_operation(
    engine: Engine, ticket_display_id: str, run_id: UUID
) -> tuple[Ticket, WorkflowRun, RefundOperation]:
    ticket, run = _load_ticket_run(engine, ticket_display_id, run_id)
    with Session(engine) as session:
        operation = session.scalar(
            select(RefundOperation).where(RefundOperation.order_id == ticket.order_id)
        )
        assert operation is not None
        return ticket, run, operation


def _assert_timeline_is_redacted(client: TestClient, run_id: UUID, customer_text: str) -> None:
    response = client.get(f"/runs/{run_id}/events")
    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    for item in items:
        label = item["label"]
        assert isinstance(label, str) and label.strip()
        assert "_" not in label
    assert customer_text not in response.text


def _assert_exactly_one_queue_tab(
    engine: Engine, ticket_display_id: str, expected_tab: str
) -> None:
    with Session(engine) as session:
        appearances = {
            tab: any(
                entry.ticket_id == ticket_display_id
                for entry in list_review_queue(session, tab, 100, 0)[0]
            )
            for tab in ("pending", "in_progress", "completed")
        }
    assert sum(appearances.values()) == 1
    assert appearances[expected_tab]


def _stable_headers(headers: Mapping[str, str]) -> dict[str, str]:
    ignored = {"date", "set-cookie", "content-length"}
    return {key.lower(): value for key, value in headers.items() if key.lower() not in ignored}
