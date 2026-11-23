"""Guarded PostgreSQL end-to-end checks for the Phase 2 seeded scenarios."""

from __future__ import annotations

import json
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr
from sqlalchemy import Engine, func, select, update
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
from app.db.models.models import (
    ActionProposal,
    Approval,
    Customer,
    Message,
    Order,
    RefundOperation,
    Ticket,
    TicketEvidence,
    User,
    WorkflowRun,
)
from app.domain.clock import FixedClock
from app.domain.enums import ComplaintCategory, RunStatus, TicketStatus
from app.services import evidence_service
from app.workflows.checkpointer import open_postgres_checkpointer
from app.workflows.production import build_production_workflow_runner
from app.workflows.runner import WorkflowRunner
from scripts.ingest_policies import ingest_policies_with_embeddings, load_policy_documents
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)
TEST_SECRET = "synthetic-phase2-exit-secret-" + "q" * 40


@dataclass
class Phase2Context:
    control: MigrationControl
    runner: WorkflowRunner
    settings: Settings
    selected_category: dict[str, ComplaintCategory]


class ScenarioWorkflowLLM(LLMClient):
    """Return deterministic typed outputs for a test-selected category."""

    def __init__(
        self,
        budget: PerRunBudget,
        pacer: TokenPacer,
        selected_category: ComplaintCategory,
    ) -> None:
        super().__init__(
            "synthetic-phase2-model",
            SecretStr("synthetic-key-never-sent"),
            LLMClientLimits(5, budget.max_model_calls, 0, 2000, pacer.tokens_per_minute, 30),
            httpx.MockTransport(lambda _request: httpx.Response(500)),
            budget,
            pacer,
        )
        self.selected_category = ClassificationCategory(selected_category.value)

    def complete_structured[ModelT: BaseModel](
        self,
        messages: Sequence[Mapping[str, object]],
        output_model: type[ModelT],
        *,
        max_output_tokens: int | None = None,
    ) -> StructuredResult[ModelT]:
        del max_output_tokens
        self.run_budget.reserve_call()
        if output_model is ClassificationOutput:
            value: BaseModel = ClassificationOutput(
                category=self.selected_category,
                confidence=ClassificationConfidence.HIGH,
                reason="Stub classification follows the test-selected category.",
                mixed_issue=False,
            )
        elif output_model is DraftProposal:
            verified = _verified_run_data(messages)
            policy_refs = _string_values(verified.get("verified_policy_refs", []))
            assert policy_refs, "retrieval must provide a citation before drafting"
            evidence_refs = _string_values(verified.get("verified_evidence_refs", []))
            value = DraftProposal(
                action=ProposalAction.REQUEST_REFUND_APPROVAL,
                reason="Code-computed eligibility permits a review proposal.",
                evidence_refs=evidence_refs[:1],
                policy_refs=policy_refs[:1],
                missing_information=(),
            )
        else:
            raise AssertionError("unexpected structured output requested by workflow")
        return StructuredResult(
            value=cast(ModelT, value),
            usage=LLMUsage(input_tokens=12, output_tokens=6, total_tokens=18),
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
            usage=LLMUsage(input_tokens=8, output_tokens=2, total_tokens=10),
        )


class Phase2EmbeddingStub:
    model = "synthetic-phase2-embedding"

    def embed_many(
        self, texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[tuple[float, ...], ...]:
        del input_type
        return tuple(tuple(0.01 for _ in range(2048)) for _ in texts)

    def close(self) -> None:
        return None


class Phase2ShippingStub:
    def get_tracking(self, display_id: str) -> TrackingResult:
        return TrackingResult(
            order_reference=display_id,
            status="delivered",
            carrier="Synthetic Carrier",
            tracking_reference="SYNTHETIC-PHASE2-TRACKING",
        )

    def close(self) -> None:
        return None


class Phase2ShippingUnavailableStub:
    def get_tracking(self, _display_id: str) -> TrackingResult:
        raise ShippingUnavailableError()

    def close(self) -> None:
        return None


@pytest.fixture(scope="module")
def phase2_context(migration_control: MigrationControl) -> Generator[Phase2Context, None, None]:
    control = migration_control
    control.reset_and_upgrade()
    with control.engine.begin() as connection:
        seed_data(connection, NOW)
    ingestion = ingest_policies_with_embeddings(
        control.engine, Phase2EmbeddingStub(), load_policy_documents()
    )
    assert ingestion.chunks_saved > 0
    assert ingestion.chunks_embedded == ingestion.chunks_saved
    _prepare_tkt111_evidence(control.engine)
    with control.engine.begin() as connection:
        # I reset these seeded terminal examples only in the guarded test database.
        connection.execute(
            update(Ticket)
            .where(Ticket.display_id.in_(("TKT-113", "TKT-114", "TKT-115")))
            .values(status=TicketStatus.RECEIVED.value)
        )

    settings = _settings(control.database_url)
    selected_category = {"value": ComplaintCategory.REFUND_REQUEST}
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    runner = build_production_workflow_runner(
        settings=settings,
        engine=control.engine,
        session_factory=sessions,
        clock=CLOCK,
        llm_factory=lambda budget, pacer: ScenarioWorkflowLLM(
            budget, pacer, selected_category["value"]
        ),
        embedding_factory=Phase2EmbeddingStub,
        shipping_factory=Phase2ShippingStub,
    )
    yield Phase2Context(control, runner, settings, selected_category)
    runner.close()


def test_seeded_workflow_matrix_matches_prd(phase2_context: Phase2Context) -> None:
    expected = {
        "TKT-102": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.WAITING_FOR_APPROVAL,
            "awaiting_review",
            None,
            ("refund_proposal",),
        ),
        "TKT-103": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.COMPLETED,
            "not_eligible",
            "RETURN_WINDOW_EXPIRED",
            ("status_card",),
        ),
        "TKT-104": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.COMPLETED,
            "waiting",
            "INSPECTION_PENDING",
            ("status_card",),
        ),
        "TKT-105": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.COMPLETED,
            "not_eligible",
            "INSPECTION_FAILED",
            ("status_card",),
        ),
        "TKT-106": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.ESCALATED,
            "escalated",
            "CONDITION_UNKNOWN",
            ("status_card",),
        ),
        "TKT-107": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.COMPLETED,
            "waiting",
            "RETURN_IN_TRANSIT",
            ("status_card",),
        ),
        "TKT-108": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.ESCALATED,
            "escalated",
            "RETURN_STATUS_UNKNOWN",
            ("status_card",),
        ),
        "TKT-109": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.ESCALATED,
            "escalated",
            "DELIVERY_DATE_MISSING",
            ("status_card",),
        ),
        "TKT-110": (
            ComplaintCategory.DAMAGED_ITEM,
            RunStatus.WAITING_FOR_CUSTOMER_INFO,
            "needs_information",
            "EVIDENCE_MISSING",
            ("status_card", "upload_request"),
        ),
        "TKT-111": (
            ComplaintCategory.DAMAGED_ITEM,
            RunStatus.WAITING_FOR_APPROVAL,
            "awaiting_review",
            None,
            ("refund_proposal",),
        ),
        "TKT-112": (
            ComplaintCategory.DAMAGED_ITEM,
            RunStatus.ESCALATED,
            "escalated",
            "DAMAGE_WINDOW_EXPIRED",
            ("status_card",),
        ),
        "TKT-113": (
            ComplaintCategory.ORDER_STATUS,
            RunStatus.COMPLETED,
            "resolved",
            None,
            ("order_card",),
        ),
        "TKT-114": (
            ComplaintCategory.ORDER_STATUS,
            RunStatus.COMPLETED,
            "resolved",
            None,
            ("order_card",),
        ),
        "TKT-115": (
            ComplaintCategory.ORDER_STATUS,
            RunStatus.COMPLETED,
            "resolved",
            None,
            ("order_card",),
        ),
        "TKT-116": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.COMPLETED,
            "waiting",
            "RETURN_NOT_RECEIVED",
            ("status_card",),
        ),
        "TKT-117": (
            ComplaintCategory.REFUND_REQUEST,
            RunStatus.WAITING_FOR_APPROVAL,
            "awaiting_review",
            None,
            ("refund_proposal",),
        ),
    }
    with Session(phase2_context.control.engine) as session:
        proposals_before = session.scalar(select(func.count()).select_from(ActionProposal)) or 0
        approvals_before = session.scalar(select(func.count()).select_from(Approval)) or 0
        refunds_before = session.scalar(select(func.count()).select_from(RefundOperation)) or 0

    for display_id, (
        category,
        expected_run,
        expected_ticket,
        expected_reason,
        card_types,
    ) in expected.items():
        phase2_context.selected_category["value"] = category
        run_id = _start_seeded_run(phase2_context, display_id)
        ticket, run, cards, checkpoint_values = _result_rows(
            phase2_context.control, display_id, run_id
        )
        assert run.status == expected_run.value, display_id
        assert ticket.status == expected_ticket, display_id
        observed_card_types = tuple(
            sorted(cast(str, message.card_type) for message in cards)
        )
        assert observed_card_types == tuple(sorted(card_types)), display_id
        reason_codes_value = checkpoint_values.get("reason_codes", [])
        reason_codes = reason_codes_value if isinstance(reason_codes_value, list) else []
        actual_reason = _enum_value(reason_codes[0]) if reason_codes else None
        assert actual_reason == expected_reason, display_id

        if expected_ticket == TicketStatus.ESCALATED.value:
            assert (
                _card_payload(cards[-1])["status_text"]
                == "A support specialist is reviewing your case."
            )
        if display_id in {"TKT-102", "TKT-111", "TKT-117"}:
            draft = checkpoint_values.get("proposal_draft")
            assert isinstance(draft, dict), display_id
            references = draft.get("policy_refs")
            assert isinstance(references, list) and references, display_id
            policy_references = checkpoint_values.get("policy_references", [])
            assert isinstance(policy_references, list), display_id
            available: set[str] = set()
            for item in policy_references:
                if not isinstance(item, dict):
                    continue
                document = item.get("document")
                version = item.get("version")
                section = item.get("section")
                if all(isinstance(value, str) for value in (document, version, section)):
                    available.add(f"{document}:{version}:{section}")
            assert set(references).issubset(available), display_id
        if display_id == "TKT-113":
            assert _card_payload(cards[0])["status_text"] == (
                "Latest verified order status: processing. Source: order record. "
                "Latest verified shipment status: delivered. Source: shipping service."
            )

    with Session(phase2_context.control.engine) as session:
        assert (
            session.scalar(select(func.count()).select_from(ActionProposal)) or 0
        ) == proposals_before + 3
        assert (
            session.scalar(select(func.count()).select_from(Approval)) or 0
        ) == approvals_before + 3
        assert (
            session.scalar(select(func.count()).select_from(RefundOperation)) or 0
        ) == refunds_before


def test_order_status_shipping_down_fault_escalates(
    phase2_context: Phase2Context,
) -> None:
    context = phase2_context
    old_runner = context.runner
    old_category = context.selected_category["value"]
    with context.control.engine.begin() as connection:
        previous_status = connection.scalar(
            select(Ticket.status).where(Ticket.display_id == "TKT-114")
        )
        assert previous_status is not None
        connection.execute(
            update(Ticket)
            .where(Ticket.display_id == "TKT-114")
            .values(status=TicketStatus.RECEIVED.value)
        )

    runner = build_production_workflow_runner(
        settings=context.settings,
        engine=context.control.engine,
        session_factory=sessionmaker(bind=context.control.engine, expire_on_commit=False),
        clock=CLOCK,
        llm_factory=lambda budget, pacer: ScenarioWorkflowLLM(
            budget, pacer, ComplaintCategory.ORDER_STATUS
        ),
        embedding_factory=Phase2EmbeddingStub,
        shipping_factory=Phase2ShippingUnavailableStub,
    )
    context.runner = runner
    context.selected_category["value"] = ComplaintCategory.ORDER_STATUS
    try:
        run_id = _start_seeded_run(context, "TKT-114")
        ticket, run, cards, _checkpoint_values = _result_rows(
            context.control, "TKT-114", run_id
        )
        assert run.status == RunStatus.ESCALATED.value
        assert ticket.status == TicketStatus.ESCALATED.value
        assert any(
            card.card_payload.get("shipping_limitation")
            == "Shipping details are unavailable, so I cannot verify the current shipment status."
            for card in cards
            if card.card_payload is not None
        )
    finally:
        runner.close()
        context.runner = old_runner
        context.selected_category["value"] = old_category
        with context.control.engine.begin() as connection:
            connection.execute(
                update(Ticket)
                .where(Ticket.display_id == "TKT-114")
                .values(status=previous_status)
            )


def test_no_applicable_policy_escalates_with_policy_not_found(
    phase2_context: Phase2Context,
) -> None:
    control = phase2_context.control
    phase2_context.selected_category["value"] = ComplaintCategory.REFUND_REQUEST
    with Session(control.engine) as session, session.begin():
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        customer = session.scalar(
            select(Customer)
            .join(User, User.id == Customer.user_id)
            .where(User.email == "ananya.customer@example.test")
        )
        assert order is not None and customer is not None
        prior_purchase_time = order.purchased_at
        order.purchased_at = datetime(2022, 12, 31, tzinfo=UTC)
        session.add(
            Ticket(
                display_id="TKT-P2-11-NO-POLICY",
                customer_id=customer.id,
                order_id=order.id,
                category=ComplaintCategory.REFUND_REQUEST.value,
                status=TicketStatus.RECEIVED.value,
                summary="Synthetic missing-policy case",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    try:
        run_id = _start_seeded_run(phase2_context, "TKT-P2-11-NO-POLICY")
        ticket, run, cards, checkpoint_values = _result_rows(control, "TKT-P2-11-NO-POLICY", run_id)
        assert run.status == RunStatus.ESCALATED.value
        assert ticket.status == TicketStatus.ESCALATED.value
        assert checkpoint_values.get("reason_codes") == ["POLICY_NOT_FOUND"]
        assert tuple(message.card_type for message in cards) == ("status_card",)
        assert (
            _card_payload(cards[0])["status_text"]
            == "A support specialist is reviewing your case."
        )
    finally:
        with control.engine.begin() as connection:
            connection.execute(
                update(Order)
                .where(Order.display_id == "ORD102")
                .values(purchased_at=prior_purchase_time)
            )


def test_bharat_cannot_read_ananya_ticket_messages_or_cards(
    phase2_context: Phase2Context,
) -> None:
    context = phase2_context
    context.selected_category["value"] = ComplaintCategory.ORDER_STATUS
    app = build_test_app(workflow_runner=context.runner)

    def override_session() -> Generator[Session, None, None]:
        with Session(context.control.engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: context.settings
    app.dependency_overrides[get_clock] = lambda: CLOCK
    with TestClient(app, raise_server_exceptions=False) as client:
        ananya_login = client.post(
            "/auth/login",
            json={"email": "ananya.customer@example.test", "password": "FakeCustomerOne!2026"},
        )
        assert ananya_login.status_code == 200
        created = client.post(
            "/tickets",
            json={
                "category": ComplaintCategory.ORDER_STATUS.value,
                "order_id": "ORD115",
                "message": "Where is my synthetic order?",
            },
        )
        assert created.status_code == 201
        display_id = created.json()["display_id"]
        owner_messages = client.get(f"/tickets/{display_id}/messages")
        assert owner_messages.status_code == 200
        assert any(item["card_type"] == "order_card" for item in owner_messages.json()["items"])
        assert client.post("/auth/logout").status_code == 204
        bharat_login = client.post(
            "/auth/login",
            json={"email": "bharat.customer@example.test", "password": "FakeCustomerTwo!2026"},
        )
        assert bharat_login.status_code == 200
        denied = client.get(f"/tickets/{display_id}/messages")
        missing = client.get("/tickets/TKT-P2-11-MISSING/messages")
        assert denied.status_code == missing.status_code == 404
        assert denied.content == missing.content
        assert "order_card" not in denied.text


def _prepare_tkt111_evidence(engine: Engine) -> None:
    """Add synthetic description/photo metadata only in the guarded database."""
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-111"))
        assert ticket is not None
        customer = session.get(Customer, ticket.customer_id)
        assert customer is not None
        message = Message(
            ticket_id=ticket.id,
            sender_role="customer",
            body="The synthetic laptop sleeve has a clear tear along its inner seam.",
            created_at=NOW,
        )
        session.add(message)
        session.commit()
        evidence_service.capture_damage_description_from_message(
            session, customer.id, ticket.display_id, message.id
        )
        session.add(
            TicketEvidence(
                ticket_id=ticket.id,
                kind="photo",
                storage_key=f"synthetic-{uuid4().hex}",
                original_name="synthetic-damage.png",
                content_type="image/png",
                size_bytes=128,
                sha256="a" * 64,
                created_at=NOW,
            )
        )
        session.commit()


def _settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(database_url),
        test_database_url=SecretStr(database_url),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-phase2-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
        llm_provider="groq",
        groq_api_key=SecretStr("synthetic-key-not-sent"),
        llm_model="synthetic-phase2-model",
        embedding_provider="nvidia",
        nvidia_api_key=SecretStr("synthetic-key-not-sent"),
        embedding_model=Phase2EmbeddingStub.model,
        workflow_max_request_time_seconds=20,
    )


def _start_seeded_run(context: Phase2Context, display_id: str) -> UUID:
    with Session(context.control.engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == display_id))
        assert ticket is not None, display_id
        customer = session.get(Customer, ticket.customer_id)
        assert customer is not None
        user = session.get(User, customer.user_id)
        assert user is not None
        result = context.runner.start(
            session,
            customer_id=customer.id,
            authenticated_user_id=user.id,
            ticket_display_id=display_id,
        )
        assert result.completed_within_request, display_id
        return result.run.run_id


def _result_rows(
    control: MigrationControl, display_id: str, run_id: UUID
) -> tuple[Ticket, WorkflowRun, tuple[Message, ...], dict[str, object]]:
    with Session(control.engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == display_id))
        run = session.get(WorkflowRun, run_id)
        assert ticket is not None and run is not None
        cards = tuple(
            message
            for message in session.scalars(
                select(Message).where(Message.ticket_id == ticket.id).order_by(Message.created_at)
            )
            if message.card_type is not None
        )
    with open_postgres_checkpointer(control.database_url) as saver:
        checkpoint = saver.get_tuple({"configurable": {"thread_id": str(run_id)}})
    assert checkpoint is not None
    values = checkpoint.checkpoint.get("channel_values", {})
    assert isinstance(values, dict)
    return ticket, run, cards, values


def _verified_run_data(messages: Sequence[Mapping[str, object]]) -> dict[str, object]:
    for message in messages:
        content = message.get("content")
        if not isinstance(content, str) or "CODE_VERIFIED_RUN_DATA_BEGIN\n" not in content:
            continue
        payload = content.split("CODE_VERIFIED_RUN_DATA_BEGIN\n", 1)[1].split(
            "\nCODE_VERIFIED_RUN_DATA_END", 1
        )[0]
        value = json.loads(payload)
        assert isinstance(value, dict)
        return value
    return {}


def _string_values(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _card_payload(message: Message) -> dict[str, object]:
    payload = message.card_payload
    assert payload is not None
    return payload


def _enum_value(value: object) -> object:
    return getattr(value, "value", value)
