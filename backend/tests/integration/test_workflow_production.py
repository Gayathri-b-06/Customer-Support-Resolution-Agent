"""Guarded end-to-end coverage for the production workflow composition."""

from __future__ import annotations

import logging
from collections.abc import Generator, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from time import monotonic, sleep
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, SecretStr
from sqlalchemy import Connection, Engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.agents.llm_client import (
    LLMClient,
    LLMClientLimits,
    LLMUsage,
    PerRunBudget,
    StructuredResult,
    TokenPacer,
    ToolCallResult,
    ToolDefinition,
)
from app.agents.schemas import (
    ClassificationCategory,
    ClassificationConfidence,
    ClassificationOutput,
    DraftProposal,
    ProposalAction,
)
from app.api.deps import get_app_settings, get_clock, get_db_session
from app.clients.embedding_client import EmbeddingInputType
from app.clients.errors import ShippingUnavailableError
from app.clients.models import TrackingResult
from app.config import Settings
from app.db.models.models import Approval, Customer, Message, Order, Ticket, User, WorkflowRun
from app.domain.clock import FixedClock
from app.domain.enums import ComplaintCategory, RunStatus
from app.policies.retrieval import PolicyRetrievalResult, RetrievedPolicyPassage
from app.services import run_service
from app.workflows import production as production_workflow
from app.workflows.checkpointer import open_postgres_checkpointer
from app.workflows.graph import build_workflow_graph
from app.workflows.production import (
    build_production_workflow_runner,
)
from app.workflows.runner import WorkflowRunner
from scripts.ingest_policies import (
    ingest_policies,
    load_policy_documents,
)
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)
TEST_SECRET = "synthetic-production-workflow-secret-" + "w" * 40


@pytest.fixture(scope="module")
def prepared_workflow_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    yield migration_control


class StubWorkflowLLM(LLMClient):
    """Return typed fake model values and count calls without network access."""

    def __init__(self, budget: PerRunBudget, pacer: TokenPacer) -> None:
        super().__init__(
            "synthetic-model",
            SecretStr("synthetic-key-that-is-never-used"),
            LLMClientLimits(5, budget.max_model_calls, 0, 2000, pacer.tokens_per_minute, 30),
            httpx.MockTransport(lambda _request: httpx.Response(500)),
            budget,
            pacer,
        )
        self.category = ClassificationCategory.ORDER_STATUS
        self.draft_calls = 0

    def complete_structured[ModelT: BaseModel](
        self,
        _messages: Sequence[Mapping[str, object]],
        output_model: type[ModelT],
        *,
        max_output_tokens: int | None = None,
    ) -> StructuredResult[ModelT]:
        del max_output_tokens
        self.run_budget.reserve_call()
        if output_model is ClassificationOutput:
            value: BaseModel = ClassificationOutput(
                category=self.category,
                confidence=ClassificationConfidence.HIGH,
                reason="The customer asks where the order is.",
                mixed_issue=False,
            )
        elif output_model is DraftProposal:
            self.draft_calls += 1
            value = DraftProposal(
                action=ProposalAction.REQUEST_REFUND_APPROVAL,
                reason="The verified rules allow a refund proposal.",
                evidence_refs=(),
                policy_refs=(),
                missing_information=(),
            )
        else:
            raise AssertionError("unexpected structured-output model in this test")
        return StructuredResult(
            value=cast(ModelT, value),
            usage=LLMUsage(input_tokens=10, output_tokens=5, total_tokens=15),
        )

    def call_tools(
        self,
        _messages: Sequence[Mapping[str, object]],
        _tools: Sequence[ToolDefinition],
        *,
        max_output_tokens: int | None = None,
        allow_no_tool_calls: bool = False,
    ) -> ToolCallResult:
        del max_output_tokens, allow_no_tool_calls
        self.run_budget.reserve_call()
        return ToolCallResult(
            calls=(),
            usage=LLMUsage(input_tokens=10, output_tokens=2, total_tokens=12),
        )


class StubEmbeddingProvider:
    model = "synthetic-embedding-model"

    def embed_many(
        self, _texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[tuple[float, ...], ...]:
        raise AssertionError(f"order-status path must not embed; got {input_type}")

    def close(self) -> None:
        return None


class StubShippingClient:
    def get_tracking(self, display_id: str) -> TrackingResult:
        return TrackingResult(
            order_reference=display_id,
            status="delivered",
            carrier="Synthetic Carrier",
            tracking_reference="SYNTHETIC-TRACKING",
        )

    def close(self) -> None:
        return None


def _settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(database_url),
        test_database_url=SecretStr(database_url),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-production-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
        llm_provider="groq",
        groq_api_key=SecretStr("synthetic-key-not-sent"),
        llm_model="synthetic-model",
        embedding_provider="nvidia",
        nvidia_api_key=SecretStr("synthetic-key-not-sent"),
        embedding_model="synthetic-embedding-model",
        workflow_max_request_time_seconds=5,
    )


def _client(
    engine: Engine,
    runner: WorkflowRunner,
    settings: Settings,
    *,
    clock: FixedClock = CLOCK,
) -> TestClient:
    app = build_test_app(workflow_runner=runner)

    def override_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_clock] = lambda: clock
    return TestClient(app, raise_server_exceptions=False)


def test_ticket_creation_uses_production_graph_and_persists_verified_order_card(
    prepared_workflow_database: MigrationControl,
) -> None:
    control = prepared_workflow_database
    settings = _settings(control.database_url)
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    runner = build_production_workflow_runner(
        settings=settings,
        engine=control.engine,
        session_factory=sessions,
        clock=CLOCK,
        llm_factory=lambda budget, pacer: StubWorkflowLLM(budget, pacer),
        embedding_factory=StubEmbeddingProvider,
        shipping_factory=StubShippingClient,
    )
    try:
        with _client(control.engine, runner, settings) as client:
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
                    "category": ComplaintCategory.ORDER_STATUS.value,
                    "order_id": "ORD102",
                    "message": "Where is my synthetic order?",
                },
            )
            assert created.status_code == 201
            body = created.json()
            assert body["run_status"] in {
                RunStatus.RUNNING.value,
                RunStatus.COMPLETED.value,
            }
            assert body["run_id"]
            deadline = monotonic() + 30
            run_status = body["run_status"]
            while run_status != RunStatus.COMPLETED.value and monotonic() < deadline:
                sleep(0.1)
                status_response = client.get(f"/runs/{body['run_id']}")
                assert status_response.status_code == 200
                run_status = status_response.json()["status"]
            assert run_status == RunStatus.COMPLETED.value
            expected_status_text = (
                "Latest verified order status: delivered. Source: order record. "
                "Latest verified shipment status: delivered. Source: shipping service."
            )
            ticket_response = client.get(f"/tickets/{body['display_id']}")
            assert ticket_response.status_code == 200
            assert ticket_response.json()["status"] == "resolved"
            assert ticket_response.json()["status_text"] == expected_status_text

            conversation = client.get(f"/tickets/{body['display_id']}/messages")
            assert conversation.status_code == 200
            cards = [item for item in conversation.json()["items"] if item["card_type"]]
            assert len(cards) == 1
            assert cards[0]["card_type"] == "order_card"
            assert cards[0]["card_payload"]["order_id"] == "ORD102"
            assert cards[0]["card_payload"]["shipment_status"] == "delivered"
            assert cards[0]["card_payload"]["ticket_status"] == "resolved"
            assert cards[0]["card_payload"]["status_text"] == expected_status_text

        with Session(control.engine) as session:
            assert session.scalar(select(func.count()).select_from(WorkflowRun)) == 1
            assert session.scalar(select(func.count()).select_from(Approval)) == 0
            agent_messages = session.scalars(
                select(Message).where(Message.sender_role == "agent")
            ).all()
            assert len(agent_messages) == 1
            user = session.scalar(select(User).where(User.email == "ananya.customer@example.test"))
            assert user is not None
    finally:
        runner.close()


class StubUnavailableShippingClient:
    def get_tracking(self, _display_id: str) -> TrackingResult:
        raise ShippingUnavailableError()

    def close(self) -> None:
        return None


def test_order_status_shipping_unavailable_escalates_without_resolving_ticket(
    prepared_workflow_database: MigrationControl,
) -> None:
    control = prepared_workflow_database
    settings = _settings(control.database_url)
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    runner = build_production_workflow_runner(
        settings=settings,
        engine=control.engine,
        session_factory=sessions,
        clock=CLOCK,
        llm_factory=lambda budget, pacer: StubWorkflowLLM(budget, pacer),
        embedding_factory=StubEmbeddingProvider,
        shipping_factory=StubUnavailableShippingClient,
    )
    try:
        with _client(control.engine, runner, settings) as client:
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
                    "category": ComplaintCategory.ORDER_STATUS.value,
                    "order_id": "ORD102",
                    "message": "Where is my synthetic order?",
                },
            )
            assert created.status_code == 201
            body = created.json()
            assert body["run_status"] == RunStatus.ESCALATED.value
            ticket_response = client.get(f"/tickets/{body['display_id']}")
            assert ticket_response.status_code == 200
            assert ticket_response.json()["status"] == "escalated"
            conversation = client.get(f"/tickets/{body['display_id']}/messages")
            assert conversation.status_code == 200
            cards = [item for item in conversation.json()["items"] if item["card_type"]]
            assert len(cards) == 1
            assert cards[0]["card_type"] == "order_card"
            assert cards[0]["card_payload"]["ticket_status"] == "escalated"
            assert cards[0]["card_payload"]["shipping_limitation"] == (
                "Shipping details are unavailable, so I cannot verify the current shipment status."
            )
    finally:
        runner.close()


def test_run_context_uses_kolkata_purchase_date(
    prepared_workflow_database: MigrationControl,
) -> None:
    engine = prepared_workflow_database.engine
    boundary_time = datetime(2026, 10, 25, 19, 0, tzinfo=UTC)
    with engine.begin() as connection:
        original_time = connection.scalar(
            select(Order.purchased_at).where(Order.display_id == "ORD102")
        )
        assert original_time is not None
        connection.execute(
            update(Order)
            .where(Order.display_id == "ORD102")
            .values(purchased_at=boundary_time)
        )
    try:
        with Session(engine) as session:
            user = session.scalar(
                select(User).where(User.email == "ananya.customer@example.test")
            )
            ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
            customer = session.scalar(
                select(Customer).join(User).where(User.email == "ananya.customer@example.test")
            )
            assert user is not None and ticket is not None and customer is not None
            _ticket, state = run_service.owned_ticket_context(
                session, customer.id, user.id, ticket.display_id, uuid4()
            )
            assert state["policy_date"] == "2026-10-26"
    finally:
        with engine.begin() as connection:
            connection.execute(
                update(Order)
                .where(Order.display_id == "ORD102")
                .values(purchased_at=original_time)
            )


def test_production_executor_rejects_a_non_postgresql_workflow_database(
    prepared_workflow_database: MigrationControl,
) -> None:
    settings = _settings(prepared_workflow_database.database_url)
    settings.database_url = SecretStr("sqlite+pysqlite:///:memory:")
    with pytest.raises(ValueError, match="configured PostgreSQL driver"):
        build_production_workflow_runner(
            settings=settings,
            engine=prepared_workflow_database.engine,
            session_factory=sessionmaker(prepared_workflow_database.engine),
            llm_factory=lambda budget, pacer: StubWorkflowLLM(budget, pacer),
            embedding_factory=StubEmbeddingProvider,
            shipping_factory=StubShippingClient,
        )


def test_eligible_order_with_no_retrieved_policy_passages_escalates_before_drafting(
    prepared_workflow_database: MigrationControl,
) -> None:
    control = prepared_workflow_database
    with control.engine.begin() as connection:
        ingest_policies(connection, load_policy_documents())

    settings = _settings(control.database_url)
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    clients: list[StubWorkflowLLM] = []

    def make_llm(budget: PerRunBudget, pacer: TokenPacer) -> StubWorkflowLLM:
        client = StubWorkflowLLM(budget, pacer)
        client.category = ClassificationCategory.REFUND_REQUEST
        clients.append(client)
        return client

    runner = build_production_workflow_runner(
        settings=settings,
        engine=control.engine,
        session_factory=sessions,
        clock=CLOCK,
        llm_factory=make_llm,
        embedding_factory=StubEmbeddingProvider,
        shipping_factory=StubShippingClient,
    )
    try:
        with _client(control.engine, runner, settings) as client:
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
                    "category": ComplaintCategory.REFUND_REQUEST.value,
                    "order_id": "ORD102",
                    "message": "zxqv unmatched synthetic text",
                },
            )
            assert created.status_code == 201
            assert created.json()["run_status"] == RunStatus.ESCALATED.value
            ticket = client.get(f"/tickets/{created.json()['display_id']}")
            assert ticket.status_code == 200
            assert ticket.json()["status"] == "escalated"

        assert clients and clients[0].draft_calls == 0
        run_id = created.json()["run_id"]
        with open_postgres_checkpointer(control.database_url) as saver:
            checkpoint = saver.get_tuple({"configurable": {"thread_id": str(run_id)}})
        assert checkpoint is not None
        values = checkpoint.checkpoint.get("channel_values", {})
        assert isinstance(values, dict)
        assert values.get("policy_references") == []
        assert values.get("eligibility_outcome") == "ESCALATE"
        assert values.get("reason_codes") == ["POLICY_NOT_FOUND"]
    finally:
        runner.close()


def test_customer_reply_resume_keeps_category_enum_at_policy_retrieval(
    prepared_workflow_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control = prepared_workflow_database
    with control.engine.begin() as connection:
        ingest_policies(connection, load_policy_documents())

    settings = _settings(control.database_url)
    # ORD110 was delivered 4 days before NOW; this keeps the synthetic ticket
    # inside its 48-hour damage-report window while testing the reply resume.
    test_clock = FixedClock(datetime(2026, 10, 23, 4, 0, tzinfo=UTC))
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    clients: list[StubWorkflowLLM] = []

    def make_llm(budget: PerRunBudget, pacer: TokenPacer) -> StubWorkflowLLM:
        client = StubWorkflowLLM(budget, pacer)
        client.category = ClassificationCategory.DAMAGED_ITEM
        clients.append(client)
        return client

    retrieval_categories: list[tuple[str, str]] = []

    def capture_retrieve_policy(
        connection: Connection,
        _embedding_client: object,
        *,
        category: ComplaintCategory,
        policy_date: date,
        query: str,
    ) -> PolicyRetrievalResult:
        del connection, policy_date, query
        value = getattr(category, "value", category)
        retrieval_categories.append((type(category).__name__, str(value)))
        return PolicyRetrievalResult(
            passages=(
                RetrievedPolicyPassage(
                    document="damaged-products",
                    version="v1",
                    section="synthetic-damage-rule",
                    content="Synthetic damage policy evidence for this test.",
                ),
            )
        )

    monkeypatch.setattr(
        production_workflow, "retrieve_policy", capture_retrieve_policy
    )
    runner = build_production_workflow_runner(
        settings=settings,
        engine=control.engine,
        session_factory=sessions,
        clock=test_clock,
        llm_factory=make_llm,
        embedding_factory=StubEmbeddingProvider,
        shipping_factory=StubShippingClient,
    )

    try:
        with _client(control.engine, runner, settings, clock=test_clock) as client:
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
                    "category": ComplaintCategory.DAMAGED_ITEM.value,
                    "order_id": "ORD110",
                    "message": "Bad item.",
                },
            )
            assert created.status_code == 201
            run_id = created.json()["run_id"]
            ticket_display_id = created.json()["display_id"]
            with Session(control.engine) as session:
                created_run = session.get(WorkflowRun, run_id)
                assert created_run is not None
                created_run_metrics = dict(created_run.metrics or {})
            assert created.json()["run_status"] == RunStatus.WAITING_FOR_CUSTOMER_INFO.value, {
                "retrieval_categories": retrieval_categories,
                "run_metrics": created_run_metrics,
            }

            def checkpoint_category() -> tuple[str, str]:
                return checkpoint_field("complaint_category")

            def checkpoint_field(field: str) -> tuple[str, str]:
                with open_postgres_checkpointer(control.database_url) as saver:
                    checkpoint = saver.get_tuple(
                        {"configurable": {"thread_id": run_id}}
                    )
                assert checkpoint is not None
                values = checkpoint.checkpoint.get("channel_values", {})
                assert isinstance(values, dict)
                saved = values.get(field)
                assert saved is not None
                value = getattr(saved, "value", saved)
                return type(saved).__name__, str(value)

            checkpoint_before_reply = checkpoint_category()
            other_enum_checkpoint_fields = {
                field: checkpoint_field(field)
                for field in (
                    "classifier_category",
                    "classifier_confidence",
                    "eligibility_outcome",
                )
            }
            reply = client.post(
                f"/tickets/{ticket_display_id}/messages",
                json={"body": "The synthetic item has a cracked edge."},
            )
            assert reply.status_code == 201
            checkpoint_after_reply = checkpoint_category()

        trace = {
            "retrieval_before_reply": retrieval_categories[0]
            if retrieval_categories
            else None,
            "checkpoint_before_reply": checkpoint_before_reply,
                "other_enum_checkpoint_fields": other_enum_checkpoint_fields,
            "retrieval_after_reply": retrieval_categories[1]
            if len(retrieval_categories) > 1
            else None,
            "checkpoint_after_reply": checkpoint_after_reply,
        }
        logging.getLogger(__name__).info("customer-resume category trace: %s", trace)
        assert retrieval_categories == [
            ("ComplaintCategory", ComplaintCategory.DAMAGED_ITEM.value),
            ("ComplaintCategory", ComplaintCategory.DAMAGED_ITEM.value),
        ], trace
        expected_checkpoint = (
                "str",
            ComplaintCategory.DAMAGED_ITEM.value,
        )
        assert checkpoint_before_reply == expected_checkpoint, trace
        assert checkpoint_after_reply == expected_checkpoint, trace
        assert other_enum_checkpoint_fields == {
            "classifier_category": ("str", ClassificationCategory.DAMAGED_ITEM.value),
            "classifier_confidence": ("str", ClassificationConfidence.HIGH.value),
            "eligibility_outcome": ("str", "NEEDS_INFORMATION"),
        }, trace
        assert clients
    finally:
        runner.close()


def test_recovery_restores_category_before_retrieve_policy(
    prepared_workflow_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control = prepared_workflow_database
    with control.engine.begin() as connection:
        ingest_policies(connection, load_policy_documents())

    settings = _settings(control.database_url)
    test_clock = FixedClock(datetime(2026, 10, 23, 4, 0, tzinfo=UTC))
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    retrieval_categories: list[str] = []

    def capture_retrieve_policy(
        connection: Connection,
        _embedding_client: object,
        *,
        category: ComplaintCategory,
        policy_date: date,
        query: str,
    ) -> PolicyRetrievalResult:
        del connection, policy_date, query
        retrieval_categories.append(type(category).__name__)
        return PolicyRetrievalResult(
            passages=(
                RetrievedPolicyPassage(
                    document="damaged-products",
                    version="v1",
                    section="synthetic-damage-rule",
                    content="Synthetic damage policy evidence for this test.",
                ),
            )
        )

    monkeypatch.setattr(
        production_workflow, "retrieve_policy", capture_retrieve_policy
    )
    runner = build_production_workflow_runner(
        settings=settings,
        engine=control.engine,
        session_factory=sessions,
        clock=test_clock,
        llm_factory=lambda budget, pacer: StubWorkflowLLM(budget, pacer),
        embedding_factory=StubEmbeddingProvider,
        shipping_factory=StubShippingClient,
    )
    recovery_runner: WorkflowRunner | None = None
    try:
        with _client(control.engine, runner, settings, clock=test_clock) as client:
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
                    "category": ComplaintCategory.DAMAGED_ITEM.value,
                    "order_id": "ORD110",
                    "message": "Bad item.",
                },
            )
        assert created.status_code == 201
        assert created.json()["run_status"] == RunStatus.WAITING_FOR_CUSTOMER_INFO.value
        run_id = created.json()["run_id"]
        ticket_display_id = created.json()["display_id"]

        with Session(control.engine) as session:
            customer_user = session.scalar(
                select(User).where(User.email == "ananya.customer@example.test")
            )
            assert customer_user is not None
            customer = session.scalar(
                select(Customer).where(Customer.user_id == customer_user.id)
            )
            assert customer is not None
            state_ticket, state = run_service.owned_ticket_context(
                session,
                customer.id,
                customer_user.id,
                ticket_display_id,
                run_id,
            )
            assert state_ticket.display_id == ticket_display_id
            state["ticket_display_id"] = ticket_display_id
            state["customer_message"] = "Bad item."

        executor = runner.executor
        assert isinstance(executor, production_workflow.ProductionWorkflowExecutor)
        budget = PerRunBudget(settings.max_model_calls_per_run)
        llm = executor.llm_factory(budget, executor.token_pacer)
        embedding = executor.embedding_factory()
        shipping = executor.shipping_factory()
        payment = executor.payment_factory()
        try:
            handlers = production_workflow._build_handlers(
                session_factory=sessions,
                clock=test_clock,
                settings=settings,
                llm=llm,
                budget=budget,
                embedding=embedding,
                shipping=shipping,
                payment=payment,
            )
            with open_postgres_checkpointer(control.database_url) as saver:
                recovery_graph = build_workflow_graph(
                    handlers,
                    checkpointer=saver,
                    max_workflow_steps=settings.max_workflow_steps,
                ).compiled
                config = cast(
                    RunnableConfig,
                    {"configurable": {"thread_id": str(run_id)}},
                )
                recovery_graph.update_state(config, state, as_node="gather_facts")
                checkpoint_state = recovery_graph.get_state(config)
                assert checkpoint_state.next == ("retrieve_policy",)
                assert type(checkpoint_state.values["complaint_category"]) is str
        finally:
            llm.close()
            embedding.close()
            shipping.close()
            payment.close()

        with Session(control.engine) as session, session.begin():
            run = session.get(WorkflowRun, run_id)
            assert run is not None
            run.status = RunStatus.RUNNING.value

        recovery_runner = build_production_workflow_runner(
            settings=settings,
            engine=control.engine,
            session_factory=sessions,
            clock=test_clock,
            llm_factory=lambda budget, pacer: StubWorkflowLLM(budget, pacer),
            embedding_factory=StubEmbeddingProvider,
            shipping_factory=StubShippingClient,
        )
        assert recovery_runner.recover_unfinished() == 1
        future = recovery_runner._get_future(UUID(run_id))
        assert future is not None
        future.result(timeout=10)
        assert retrieval_categories == ["ComplaintCategory", "ComplaintCategory"]
    finally:
        runner.close()
        if recovery_runner is not None:
            recovery_runner.close()
