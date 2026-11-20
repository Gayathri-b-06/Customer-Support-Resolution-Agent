"""Regression coverage for an eligible production draft reaching tool gathering."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from pydantic import BaseModel, SecretStr
from sqlalchemy import Engine, select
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
from app.clients.embedding_client import EmbeddingInputType
from app.clients.models import TrackingResult
from app.config import Settings
from app.db.models.models import Customer, User
from app.domain.clock import FixedClock
from app.domain.enums import RunStatus
from app.workflows.production import build_production_workflow_runner
from scripts.seed_data import seed_data
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

SEED_NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
ELIGIBLE_NOW = datetime(2026, 11, 2, 18, 20, tzinfo=UTC)
TEST_SECRET = "synthetic-p2-13-secret-" + "x" * 40


@pytest.fixture(scope="module")
def eligible_workflow_control(
    migration_control: MigrationControl,
    ingest_synthetic_policy_citations: Callable[[Engine, str], None],
) -> MigrationControl:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, SEED_NOW)
    ingest_synthetic_policy_citations(migration_control.engine, "synthetic-embedding-model")
    return migration_control


class EligibleDraftLLM(LLMClient):
    """Return safe synthetic outputs and record whether tools were offered."""

    def __init__(self, budget: PerRunBudget, pacer: TokenPacer) -> None:
        super().__init__(
            "synthetic-model",
            SecretStr("synthetic-key-never-sent"),
            LLMClientLimits(5, budget.max_model_calls, 0, 2000, pacer.tokens_per_minute, 30),
            httpx.MockTransport(lambda _request: httpx.Response(500)),
            budget,
            pacer,
        )
        self.tool_gathering_called = False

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
                category=ClassificationCategory.REFUND_REQUEST,
                confidence=ClassificationConfidence.HIGH,
                reason="The synthetic ticket asks for a refund.",
                mixed_issue=False,
            )
        elif output_model is DraftProposal:
            verified_policy_refs = _verified_policy_refs(_messages)
            assert verified_policy_refs, "the eligible run must supply verified citations"
            value = DraftProposal(
                action=ProposalAction.REQUEST_REFUND_APPROVAL,
                reason="The code-verified rules allow a proposal draft.",
                evidence_refs=(),
                policy_refs=verified_policy_refs[:1],
                missing_information=(),
            )
        else:
            raise AssertionError("unexpected structured-output model")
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
        self.tool_gathering_called = True
        return ToolCallResult(
            calls=(),
            usage=LLMUsage(input_tokens=10, output_tokens=2, total_tokens=12),
        )


def _verified_policy_refs(messages: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
    for message in messages:
        content = message.get("content")
        if not isinstance(content, str) or "CODE_VERIFIED_RUN_DATA_BEGIN\n" not in content:
            continue
        encoded = content.split("CODE_VERIFIED_RUN_DATA_BEGIN\n", 1)[1].split(
            "\nCODE_VERIFIED_RUN_DATA_END", 1
        )[0]
        value = json.loads(encoded)
        if isinstance(value, dict):
            references = value.get("verified_policy_refs")
            if isinstance(references, list):
                return tuple(item for item in references if isinstance(item, str))
    return ()


class SyntheticEmbeddingProvider:
    model = "synthetic-embedding-model"

    def embed_many(
        self, texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[tuple[float, ...], ...]:
        del input_type
        return tuple(tuple(0.01 for _ in range(2048)) for _ in texts)

    def close(self) -> None:
        return None


class SyntheticShippingClient:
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
        evidence_dir=Path("synthetic-p2-13-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
        llm_provider="groq",
        groq_api_key=SecretStr("synthetic-key-never-sent"),
        llm_model="synthetic-model",
        embedding_provider="nvidia",
        nvidia_api_key=SecretStr("synthetic-key-never-sent"),
        embedding_model="synthetic-embedding-model",
        workflow_max_request_time_seconds=10,
    )


def test_eligible_run_reaches_tool_gathering_without_failing(
    eligible_workflow_control: MigrationControl,
) -> None:
    control = eligible_workflow_control
    settings = _settings(control.database_url)
    sessions = sessionmaker(bind=control.engine, expire_on_commit=False)
    clients: list[EligibleDraftLLM] = []

    def make_llm(budget: PerRunBudget, pacer: TokenPacer) -> EligibleDraftLLM:
        client = EligibleDraftLLM(budget, pacer)
        clients.append(client)
        return client

    runner = build_production_workflow_runner(
        settings=settings,
        engine=control.engine,
        session_factory=sessions,
        clock=FixedClock(ELIGIBLE_NOW),
        llm_factory=make_llm,
        embedding_factory=SyntheticEmbeddingProvider,
        shipping_factory=SyntheticShippingClient,
    )
    try:
        with Session(control.engine) as session:
            user = session.scalar(
                select(User).where(User.email == "ananya.customer@example.test")
            )
            customer = session.scalar(
                select(Customer).join(User).where(User.email == "ananya.customer@example.test")
            )
            assert user is not None and customer is not None
            result = runner.start(
                session,
                customer_id=customer.id,
                authenticated_user_id=user.id,
                ticket_display_id="TKT-102",
            )

        assert clients and clients[0].tool_gathering_called
        assert result.run.status is RunStatus.WAITING_FOR_APPROVAL
    finally:
        runner.close()
