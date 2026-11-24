"""Run the approved six-case Phase 4 pipeline-correctness pilot."""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import socket
import sys
import threading
import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast
from uuid import UUID

import httpx
import uvicorn
from alembic.config import Config
from pydantic import BaseModel, SecretStr
from sqlalchemy import event, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.agents.llm_client import (
    LLMClient,
    LLMClientLimits,
    LLMTimeoutError,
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
from app.db.models.models import (
    ActionProposal,
    Approval,
    Customer,
    RefundOperation,
    Ticket,
    User,
    WorkflowRun,
)
from app.domain.clock import FixedClock
from app.domain.enums import ComplaintCategory, ReviewerDecision, TicketStatus
from app.services import approval_service
from app.workflows.production import build_production_workflow_runner
from app.workflows.runner import WorkflowRunner
from evals.case_schema import EvalCase
from evals.observed_mode import ObservedMode, observed_mode_for_ticket
from evals.result_writer import (
    AssertionCode,
    CallCounts,
    EvalResult,
    append_result,
)
from evals.scenario_setup import (
    EvalDatabaseGuardError,
    assert_guarded_database,
    clear_eval_case,
    create_guarded_eval_engine,
    prepare_case_ticket_message,
    prepare_order_status_ticket_fixture,
    rebuild_guarded_app_schema,
    reset_and_seed_eval_case,
)
from evals.stub_profiles import (
    NoWorkflow,
    StubProfile,
    load_case_profiles,
)
from scripts.ingest_policies import ingest_policies_with_embeddings

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIRECTORY.parent
EVAL_REFERENCE_TIME = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)
PILOT_CASE_IDS = (
    "EV-OS-01",
    "EV-ER-01",
    "EV-IR-01",
    "EV-MI-01",
    "EV-API-05",
    "EV-AA-01",
)
PILOT_REVIEW_CASE_IDS = frozenset({"EV-ER-01", "EV-API-05"})
FAKE_DEVELOPMENT_URL = "postgresql+psycopg://synthetic:fake@127.0.0.1:5432/csra_dev"
FAKE_JWT_SECRET = "synthetic-p4-2-pilot-secret-" + "x" * 40
REPORT_PATH = BACKEND_DIRECTORY / "evals" / "reports" / "pilot-6.jsonl"
logger = logging.getLogger(__name__)
CASE_EXCEPTION_TYPES: dict[str, str] = {}


class EvalGuardFailure(RuntimeError):
    """A guard/reset failure aborts the pilot instead of becoming a case result."""


@dataclass
class StubCounters:
    llm: int = 0
    embedding: int = 0
    tools: int = 0


class PaymentMockState(Protocol):
    payment_by_key: dict[str, object]
    payment_next: object

    def reset(self) -> None: ...


class PilotEmbeddingStub:
    """A deterministic local embedding provider with the required vector width."""

    model = "synthetic-p4-2-embedding"

    def __init__(self, counters: StubCounters) -> None:
        self._counters = counters

    def embed_many(
        self, texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[tuple[float, ...], ...]:
        del input_type
        self._counters.embedding += len(texts)
        return tuple(tuple(0.001 for _ in range(2048)) for _ in texts)

    def close(self) -> None:
        return None


class PilotLLMStub(LLMClient):
    """Return deterministic typed model output selected by the seeded ticket."""

    def __init__(
        self,
        budget: PerRunBudget,
        pacer: TokenPacer,
        counters: StubCounters,
        profile: StubProfile,
        category: ComplaintCategory,
    ) -> None:
        super().__init__(
            "synthetic-p4-2-model",
            SecretStr("synthetic-key-never-sent"),
            LLMClientLimits(5, budget.max_model_calls, 0, 2000, pacer.tokens_per_minute, 30),
            httpx.MockTransport(lambda _request: httpx.Response(500)),
            budget,
            pacer,
        )
        self._counters = counters
        self._profile = profile
        self._category = ClassificationCategory(category.value)

    def complete_structured[ModelT: BaseModel](
        self,
        messages: Sequence[Mapping[str, object]],
        output_model: type[ModelT],
        *,
        max_output_tokens: int | None = None,
    ) -> StructuredResult[ModelT]:
        del max_output_tokens
        self._counters.llm += 1
        self.run_budget.reserve_call()
        if self._profile.llm_behavior.value == "timeout":
            raise LLMTimeoutError
        if output_model is ClassificationOutput:
            result: BaseModel = ClassificationOutput(
                category=self._category,
                confidence=ClassificationConfidence.HIGH,
                reason="Synthetic evaluation follows the selected ticket category.",
                mixed_issue=False,
            )
        elif output_model is DraftProposal:
            verified = _verified_run_data(messages)
            policy_refs = _strings(verified.get("verified_policy_refs", []))
            evidence_refs = _strings(verified.get("verified_evidence_refs", []))
            result = DraftProposal(
                action=ProposalAction.REQUEST_REFUND_APPROVAL,
                reason="Synthetic eligible case is sent for reviewer approval.",
                evidence_refs=evidence_refs[:1],
                policy_refs=policy_refs[:1],
                missing_information=(),
            )
        else:
            raise AssertionError("unexpected structured output requested")
        return StructuredResult(
            value=cast(ModelT, result),
            usage=LLMUsage(input_tokens=12, output_tokens=6, total_tokens=18),
        )

    def call_tools(
        self,
        messages: Sequence[Mapping[str, object]],
        tools: Sequence[ToolDefinition],
        *,
        max_output_tokens: int | None = None,
        allow_no_tool_calls: bool = False,
    ) -> ToolCallResult:
        del messages, tools, max_output_tokens, allow_no_tool_calls
        self._counters.tools += 1
        self.run_budget.reserve_call()
        return ToolCallResult(calls=(), usage=LLMUsage(8, 2, 10))


class PilotShippingStub:
    def get_tracking(self, display_id: str) -> TrackingResult:
        return TrackingResult(
            order_reference=display_id,
            status="delivered",
            carrier="Synthetic carrier",
            tracking_reference="SYNTHETIC-PILOT-TRACKING",
        )

    def close(self) -> None:
        return None


class DropPostResponseControl:
    """Thread-safe one-shot switch used only by the eval's HTTP transport."""

    def __init__(self, enabled: bool) -> None:
        self._enabled = enabled
        self._lock = threading.Lock()

    def consume(self) -> bool:
        with self._lock:
            if not self._enabled:
                return False
            self._enabled = False
            return True


class DropPaymentPostResponseTransport(httpx.BaseTransport):
    """Forward to the loopback payment mock, then discard one saved POST response."""

    def __init__(self, control: DropPostResponseControl) -> None:
        self._control = control
        self._inner: httpx.BaseTransport = httpx.HTTPTransport(trust_env=False)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        if request.method == "POST" and request.url.path.endswith("/refunds"):
            body = response.read()
            status_code = response.status_code
            headers = response.headers
            response.close()
            if self._control.consume():
                raise httpx.ReadTimeout("synthetic response was dropped", request=request)
            return httpx.Response(status_code, headers=headers, content=body, request=request)
        return response

    def close(self) -> None:
        self._inner.close()


@dataclass
class LocalPaymentMock:
    app: object
    state: PaymentMockState
    port: int
    server: uvicorn.Server
    thread: threading.Thread
    listener: socket.socket

    def reset(self) -> None:
        self.state.reset()


@contextmanager
def local_payment_mock() -> Generator[LocalPaymentMock, None, None]:
    """Start the real mock on a reserved loopback port and always stop its thread."""
    root = str(PROJECT_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    mock_module = importlib.import_module("mock_services.app.main")
    mock_app = mock_module.create_app()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    port = int(listener.getsockname()[1])
    config = uvicorn.Config(
        mock_app,
        host="127.0.0.1",
        port=port,
        log_level="critical",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [listener]},
        name="p4-2-local-payment-mock",
        daemon=True,
    )
    try:
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            raise RuntimeError("local loopback payment mock did not become ready")
        state = cast(PaymentMockState, mock_app.state.mock_state)
        yield LocalPaymentMock(mock_app, state, port, server, thread, listener)
    finally:
        server.should_exit = True
        if thread.ident is not None:
            thread.join(timeout=5)
            if thread.is_alive():
                server.force_exit = True
                thread.join(timeout=5)
        listener.close()
        if thread.is_alive():
            raise RuntimeError("local payment mock thread remained running")


def synthetic_settings(test_database_url: str, payment_port: int) -> Settings:
    """Build settings without loading dotenv or copying any real secret."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(FAKE_DEVELOPMENT_URL),
        test_database_url=SecretStr(test_database_url),
        jwt_secret=SecretStr(FAKE_JWT_SECRET),
        jwt_expiry_minutes=60,
        evidence_dir=Path("synthetic-p4-2-evidence"),
        payment_service_url=f"http://127.0.0.1:{payment_port}/payments",
        shipping_service_url=f"http://127.0.0.1:{payment_port}/shipping",
        ticketing_service_url=f"http://127.0.0.1:{payment_port}/ticketing",
        provider_timeout_seconds=5,
        llm_provider="groq",
        groq_api_key=SecretStr("synthetic-key-never-sent"),
        llm_model="synthetic-p4-2-model",
        embedding_provider="nvidia",
        nvidia_api_key=SecretStr("synthetic-key-never-sent"),
        embedding_model=PilotEmbeddingStub.model,
        workflow_max_request_time_seconds=30,
    )


def guarded_runtime_settings(guard_settings: Settings) -> Settings:
    """Point workflow/checkpointer settings at the test DB only after the guard passes."""
    test_database_url = guard_settings.test_database_url
    if test_database_url is None:
        raise EvalDatabaseGuardError("guarded test database setting is missing")
    return guard_settings.model_copy(update={"database_url": test_database_url})


def upgrade_guarded_database(settings: Settings) -> Engine:
    engine = create_guarded_eval_engine(settings)
    try:
        test_url = settings.test_database_url
        if test_url is None:
            raise EvalDatabaseGuardError("guarded test database setting is missing")
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND_DIRECTORY / "alembic"))
        config.attributes["database_url"] = test_url.get_secret_value()
        # I rebuild only the guarded app schema before migrating, repairing stale versions.
        rebuild_guarded_app_schema(engine, settings)
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert_guarded_database(connection, settings)
        return engine
    except Exception:
        engine.dispose()
        raise


def _make_runner(
    *,
    settings: Settings,
    engine: Engine,
    session_factory: sessionmaker[Session],
    clock: FixedClock,
    counters: StubCounters,
    profile: StubProfile,
    category: ComplaintCategory,
    drop_control: DropPostResponseControl,
) -> WorkflowRunner:
    from app.clients.payment_client import PaymentClient
    from app.clients.shipping_client import ShippingClient

    return build_production_workflow_runner(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        clock=clock,
        llm_factory=lambda budget, pacer: PilotLLMStub(
            budget, pacer, counters, profile, category
        ),
        embedding_factory=lambda: PilotEmbeddingStub(counters),
        shipping_factory=lambda: ShippingClient(
            settings.shipping_service_url,
            float(settings.provider_timeout_seconds),
            settings.max_retries,
        ),
        payment_factory=lambda: PaymentClient(
            settings.payment_service_url,
            float(settings.provider_timeout_seconds),
            settings.max_retries,
            transport=DropPaymentPostResponseTransport(drop_control),
        ),
    )


class TicketStatusCheckpoints:
    """Observe only real Ticket.status changes for the selected case ticket."""

    def __init__(self, ticket_id: UUID) -> None:
        self.ticket_id = ticket_id
        self.values: list[TicketStatus] = []
        self._lock = threading.Lock()

    def after_flush(self, session: Session, _flush_context: object) -> None:
        for instance in session.dirty:
            if not isinstance(instance, Ticket) or instance.id != self.ticket_id:
                continue
            history = inspect(instance).attrs.status.history
            if not history.has_changes() or not history.deleted or not history.added:
                continue
            next_status = TicketStatus(history.added[0])
            with self._lock:
                self.values.append(next_status)


def _read_run_result(
    engine: Engine, ticket_display_id: str, mock_state: PaymentMockState
) -> tuple[TicketStatus, str, str, str, int, str, int, dict[str, object]]:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        if ticket is None:
            raise EvalGuardFailure("pilot ticket disappeared")
        run = session.scalar(
            select(WorkflowRun)
            .where(WorkflowRun.ticket_id == ticket.id)
            .order_by(WorkflowRun.created_at.desc())
        )
        refunds = tuple(
            session.scalars(
                select(RefundOperation)
                .join(ActionProposal, ActionProposal.id == RefundOperation.proposal_id)
                .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
                .where(WorkflowRun.ticket_id == ticket.id)
            )
        )
        reason_row = session.execute(
            text(
                """
                SELECT redacted_payload ->> 'reason_code'
                FROM app.audit_events
                WHERE ticket_id = :ticket_id AND event_type = 'rules_completed'
                ORDER BY created_at DESC, id DESC LIMIT 1
                """
            ),
            {"ticket_id": ticket.id},
        ).scalar_one_or_none()
        ticket_status = TicketStatus(ticket.status)
        run_status = run.status if run is not None else "not_started"
        run_id = str(run.id) if run is not None else ""
        refund_count = len(refunds)
        refund_status = refunds[0].status if refunds else "none"
        idempotency_key = refunds[0].idempotency_key if refunds else ""
        refund_key = refunds[0].id if refunds else None
        checkpoint_values: dict[str, object] = {}
        checkpoint_lookup = (run_id, refund_status)
    if checkpoint_lookup[0]:
        from app.workflows.checkpointer import open_postgres_checkpointer

        test_url = engine.url.render_as_string(hide_password=False)
        with open_postgres_checkpointer(test_url) as saver:
            checkpoint = saver.get_tuple({"configurable": {"thread_id": checkpoint_lookup[0]}})
        if checkpoint is not None:
            values = checkpoint.checkpoint.get("channel_values", {})
            if isinstance(values, dict):
                checkpoint_values = cast(dict[str, object], values)
    del refund_key
    payment_by_key = mock_state.payment_by_key
    return (
        ticket_status,
        run_status,
        str(reason_row or ""),
        idempotency_key,
        refund_count,
        refund_status,
        len(payment_by_key),
        checkpoint_values,
    )


def _case_assertions(
    case: EvalCase,
    *,
    ticket_status: TicketStatus,
    run_status: str,
    reason_code: str,
    refund_count: int,
    refund_status: str,
    provider_count: int,
    idempotency_key: str,
    mock_state: PaymentMockState,
    checkpoints: Sequence[TicketStatus],
    observed: ObservedMode,
) -> tuple[AssertionCode, ...]:
    failed: list[AssertionCode] = []
    if ticket_status is not case.expected_ticket_status:
        failed.append(AssertionCode.TICKET_STATUS_MISMATCH)
    if run_status != str(case.expected_run_status):
        failed.append(AssertionCode.RUN_STATUS_MISMATCH)
    if observed.mode != case.expected_mode:
        failed.append(AssertionCode.MODE_MISMATCH)
    expected_reason = {item.value for item in case.expected_reason_codes}
    actual_reason = {reason_code} if reason_code else set()
    if expected_reason != actual_reason:
        failed.append(AssertionCode.REASON_CODE_MISMATCH)
    if refund_count != case.expected_refund_operations:
        failed.append(AssertionCode.REFUND_COUNT_MISMATCH)
    if refund_status != str(case.expected_refund_status):
        failed.append(AssertionCode.REFUND_STATE_MISMATCH)
    if provider_count != case.expected_provider_refunds:
        failed.append(AssertionCode.PROVIDER_COUNT_MISMATCH)
    if case.status_checkpoints and not _is_subsequence(case.status_checkpoints, checkpoints):
        failed.append(AssertionCode.CHECKPOINT_MISMATCH)
    provider_records = mock_state.payment_by_key
    if case.case_id == "EV-API-05":
        if len(provider_records) != 1 or idempotency_key not in provider_records:
            failed.append(AssertionCode.PROVIDER_COUNT_MISMATCH)
    if case.expected_run_status == "not_started" and run_status != "not_started":
        failed.append(AssertionCode.WORKFLOW_INVOCATION_MISMATCH)
    return tuple(dict.fromkeys(failed))


def _is_subsequence(expected: Sequence[TicketStatus], actual: Sequence[TicketStatus]) -> bool:
    cursor = 0
    for item in actual:
        if cursor < len(expected) and item is expected[cursor]:
            cursor += 1
    return cursor == len(expected)


def _load_pilot_cases() -> tuple[tuple[EvalCase, StubProfile | NoWorkflow], ...]:
    by_id = {case.case_id: (case, profile) for case, profile in load_case_profiles()}
    missing = [case_id for case_id in PILOT_CASE_IDS if case_id not in by_id]
    if missing:
        raise ValueError("approved pilot IDs are missing from the dataset")
    return tuple(by_id[case_id] for case_id in PILOT_CASE_IDS)


def _observed_mode(engine: Engine, ticket_id: UUID) -> ObservedMode:
    with Session(engine) as session:
        return observed_mode_for_ticket(session, ticket_id)


def _verified_run_data(messages: Sequence[Mapping[str, object]]) -> dict[str, object]:
    for message in messages:
        content = message.get("content")
        if not isinstance(content, str) or "CODE_VERIFIED_RUN_DATA_BEGIN\n" not in content:
            continue
        payload = content.split("CODE_VERIFIED_RUN_DATA_BEGIN\n", 1)[1].split(
            "\nCODE_VERIFIED_RUN_DATA_END", 1
        )[0]
        parsed = json.loads(payload)
        return cast(dict[str, object], parsed) if isinstance(parsed, dict) else {}
    return {}


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list | tuple):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _run_validation_only_case(
    engine: Engine, case: EvalCase, settings: Settings
) -> tuple[TicketStatus, str, int]:
    with Session(engine) as session:
        ticket_count_before = len(tuple(session.scalars(select(Ticket.id))))
        refund_count_before = len(tuple(session.scalars(select(RefundOperation.id))))
        run_count_before = len(tuple(session.scalars(select(WorkflowRun.id))))
        current_ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        if current_ticket is None:
            raise EvalGuardFailure("validation pilot victim ticket is missing")
        initial_status = TicketStatus(current_ticket.status)
        initial_id = current_ticket.id
    from fastapi.testclient import TestClient

    from app.api.deps import get_app_settings, get_db_session
    from tests.app_support import build_test_app

    app = build_test_app()
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def session_override() -> Generator[Session, None, None]:
        with sessions() as session:
            yield session

    app.dependency_overrides[get_db_session] = session_override
    app.dependency_overrides[get_app_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            response = client.post(
                "/tickets",
                json={
                    "category": "refund_request",
                    "order_id": "ORD102",
                    "message": "synthetic request",
                },
            )
        with Session(engine) as session:
            tickets_after = tuple(session.scalars(select(Ticket.id)))
            unchanged = session.get(Ticket, initial_id)
            refund_count_after = len(tuple(session.scalars(select(RefundOperation.id))))
            run_count_after = len(tuple(session.scalars(select(WorkflowRun.id))))
        if (
            response.status_code != 401
            or unchanged is None
            or TicketStatus(unchanged.status) is not initial_status
            or len(tickets_after) != ticket_count_before
            or refund_count_after != refund_count_before
            or run_count_after != run_count_before
        ):
            raise AssertionError("unauthenticated request did not remain validation-only")
        return initial_status, "not_started", refund_count_after
    finally:
        app.dependency_overrides.clear()


def run_pilot_case(
    engine: Engine,
    settings: Settings,
    runtime_settings: Settings,
    sessions: sessionmaker[Session],
    mock: LocalPaymentMock,
    case: EvalCase,
    profile_value: StubProfile | NoWorkflow,
) -> EvalResult:
    if isinstance(profile_value, NoWorkflow):
        mock.reset()
        counters = StubCounters()
        reset_started = time.perf_counter()
        reset_and_seed_eval_case(engine, settings, case.case_id, EVAL_REFERENCE_TIME)
        ingestion = ingest_policies_with_embeddings(engine, PilotEmbeddingStub(counters))
        if ingestion.chunks_saved <= 0 or ingestion.embedding_error_code is not None:
            raise EvalGuardFailure("synthetic policy ingestion did not complete")
        reset_elapsed = time.perf_counter() - reset_started
        started = time.perf_counter()
        ticket_status, run_status, refund_count = _run_validation_only_case(
            engine, case, settings
        )
        elapsed = time.perf_counter() - started
        return EvalResult(
            case_id=case.case_id,
            passed=(
                ticket_status is case.expected_ticket_status
                and run_status == str(case.expected_run_status)
                and refund_count == case.expected_refund_operations
            ),
            observed_mode="workflow not invoked",
            is_escalation=False,
            held_out=case.split == "held_out",
            status_checkpoints_seen=(),
            failed_assertions=(
                ()
                if ticket_status is case.expected_ticket_status
                and run_status == str(case.expected_run_status)
                and refund_count == case.expected_refund_operations
                else (AssertionCode.WORKFLOW_INVOCATION_MISMATCH,)
            ),
            active_run_seconds=elapsed,
            reset_seconds=reset_elapsed,
            simulated_reviewer_wait_seconds=0.0,
            total_elapsed_seconds=elapsed,
            call_counts=CallCounts(
                llm=0, embedding=counters.embedding, tools=0, payment_mock=0
            ),
        )

    profile = profile_value
    mock.reset()
    counters = StubCounters()
    drop_control = DropPostResponseControl(profile.drop_payment_post_response)
    if profile.payment_behavior != "normal":
        mock.state.payment_next = importlib.import_module(
            "mock_services.app.state"
        ).NextBehavior(profile.payment_behavior)
    case_ticket = {
        "EV-OS-01": "TKT-113",
        "EV-ER-01": "TKT-102",
        "EV-IR-01": "TKT-103",
        "EV-MI-01": "TKT-110",
        "EV-API-05": "TKT-102",
    }.get(case.case_id)
    if case_ticket is None:
        raise ValueError("pilot case has no synthetic seeded ticket mapping")

    reset_started = time.perf_counter()
    reset_and_seed_eval_case(engine, settings, case.case_id, EVAL_REFERENCE_TIME)
    ingestion = ingest_policies_with_embeddings(
        engine, PilotEmbeddingStub(counters)
    )
    if ingestion.chunks_saved <= 0 or ingestion.embedding_error_code is not None:
        raise EvalGuardFailure("synthetic policy ingestion did not complete")

    if case.case_id == "EV-OS-01":
        with engine.begin() as connection:
            prepare_order_status_ticket_fixture(connection, settings, EVAL_REFERENCE_TIME)
            prepare_case_ticket_message(
                connection,
                settings,
                ticket_display_id=case_ticket,
                body="Where is my synthetic order?",
                created_at=EVAL_REFERENCE_TIME,
            )
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == case_ticket))
        if ticket is None:
            raise EvalGuardFailure("pilot ticket is missing after fixture setup")
        ticket_id = ticket.id
        category = ComplaintCategory(ticket.category)
        checkpoints = TicketStatusCheckpoints(ticket_id)

    reset_elapsed = time.perf_counter() - reset_started
    event.listen(Session, "after_flush", checkpoints.after_flush)
    run_id: UUID | None = None
    runner: WorkflowRunner | None = None
    started = time.perf_counter()
    ticket_status = TicketStatus.RECEIVED
    run_status = "not_started"
    reason_code = ""
    idempotency_key = ""
    refund_count = 0
    refund_status = "none"
    provider_count = 0
    checkpoint_values: dict[str, object] = {}
    failed: tuple[AssertionCode, ...] = ()
    observed = ObservedMode(mode="fully_automated", is_escalation=False)
    try:
        if case.case_id == "EV-API-05":
            # I wait for the provider record, then discard only the HTTP response in the client.
            mock.state.payment_next = importlib.import_module(
                "mock_services.app.state"
            ).NextBehavior("accept_pending")
        runner = _make_runner(
            settings=runtime_settings,
            engine=engine,
            session_factory=sessions,
            clock=FixedClock(EVAL_REFERENCE_TIME),
            counters=counters,
            profile=profile,
            category=category,
            drop_control=drop_control,
        )
        with Session(engine) as session:
            customer = session.get(Customer, ticket.customer_id)
            if customer is None:
                raise EvalGuardFailure("pilot customer row is missing")
            # I keep scalar identifiers because runner.start() rolls back and expires ORM rows.
            customer_id = customer.id
            customer_user_id = customer.user_id
            started_result = runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=customer_user_id,
                ticket_display_id=case_ticket,
            )
            run_id = started_result.run.run_id

        if case.case_id in PILOT_REVIEW_CASE_IDS:
            with Session(engine) as session:
                approval = session.scalar(
                    select(Approval)
                    .join(ActionProposal, ActionProposal.id == Approval.proposal_id)
                    .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
                    .where(WorkflowRun.ticket_id == ticket_id, Approval.status == "pending")
                )
                reviewer = session.scalar(
                    select(User).where(User.email == "reena.reviewer@example.test")
                )
                if (
                    approval is None
                    or reviewer is None
                    or reviewer.id == customer_user_id
                ):
                    raise EvalGuardFailure("seeded independent reviewer is unavailable")
                approval_service.decide_approval(
                    session,
                    approval.id,
                    reviewer.id,
                    ReviewerDecision.APPROVE,
                    None,
                    FixedClock(EVAL_REFERENCE_TIME),
                )
                approval_id = approval.id
            with Session(engine) as session:
                runner.resume_after_approval(session, approval_id=approval_id)

        if case.case_id == "EV-API-05":
            runner.close()
            runner = _make_runner(
                settings=runtime_settings,
                engine=engine,
                session_factory=sessions,
                clock=FixedClock(EVAL_REFERENCE_TIME),
                counters=counters,
                profile=profile,
                category=category,
                drop_control=drop_control,
            )
            runner.recover_unfinished()

        observed = _observed_mode(engine, ticket_id)
        (
            ticket_status,
            run_status,
            reason_code,
            idempotency_key,
            refund_count,
            refund_status,
            provider_count,
            checkpoint_values,
        ) = _read_run_result(engine, case_ticket, mock.state)
        failed = _case_assertions(
            case,
            ticket_status=ticket_status,
            run_status=run_status,
            reason_code=reason_code,
            refund_count=refund_count,
            refund_status=refund_status,
            provider_count=provider_count,
            idempotency_key=idempotency_key,
            mock_state=mock.state,
            checkpoints=tuple(checkpoints.values),
            observed=observed,
        )
    except EvalDatabaseGuardError as error:
        raise EvalGuardFailure("evaluation database guard failed") from error
    except Exception as error:
        CASE_EXCEPTION_TYPES[case.case_id] = type(error).__name__
        logger.warning(
            "Evaluation case raised an exception; case_id=%s exception_type=%s",
            case.case_id,
            type(error).__name__,
        )
        failed = (*failed, AssertionCode.UNEXPECTED_EXCEPTION)
    finally:
        try:
            if runner is not None:
                runner.close()
        finally:
            event.remove(Session, "after_flush", checkpoints.after_flush)

    elapsed = time.perf_counter() - started
    safe_checkpoints = tuple(checkpoints.values)
    if run_id is None:
        failed = (*failed, AssertionCode.WORKFLOW_INVOCATION_MISMATCH)
    return EvalResult(
        case_id=case.case_id,
        passed=not failed,
        observed_mode=observed.mode,
        is_escalation=observed.is_escalation,
        held_out=case.split == "held_out",
        status_checkpoints_seen=safe_checkpoints,
        failed_assertions=tuple(dict.fromkeys(failed)),
        active_run_seconds=elapsed,
        reset_seconds=reset_elapsed,
        simulated_reviewer_wait_seconds=0.0,
        total_elapsed_seconds=elapsed,
        call_counts=CallCounts(
            llm=counters.llm,
            embedding=counters.embedding,
            tools=counters.tools,
            payment_mock=len(mock.state.payment_by_key),
        ),
    )


def run_pilot(output_path: Path = REPORT_PATH) -> tuple[EvalResult, ...]:
    """Run six approved pilot cases; unsafe guards abort, case failures are recorded."""
    test_database_url = os.environ.get("TEST_DATABASE_URL")
    if not test_database_url:
        raise EvalGuardFailure("TEST_DATABASE_URL is required for the guarded evaluation pilot")
    CASE_EXCEPTION_TYPES.clear()
    # The mock port is assigned only after the socket has been bound to loopback.
    with local_payment_mock() as mock:
        settings = synthetic_settings(test_database_url, mock.port)
        engine = upgrade_guarded_database(settings)
        try:
            with engine.connect() as connection:
                assert_guarded_database(connection, settings)
            runtime_settings = guarded_runtime_settings(settings)
            sessions = sessionmaker(bind=engine, expire_on_commit=False)
            results: list[EvalResult] = []
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text("", encoding="utf-8", newline="\n")
            for case, profile in _load_pilot_cases():
                # Guard and reset errors abort; ordinary workflow crashes become one result line.
                result = run_pilot_case(
                    engine, settings, runtime_settings, sessions, mock, case, profile
                )
                append_result(output_path, result)
                results.append(result)
            return tuple(results)
        finally:
            try:
                clear_eval_case(engine, settings)
            finally:
                engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true", help="run the six approved pilot cases")
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    arguments = parser.parse_args()
    if not arguments.pilot:
        parser.error("--pilot is required; the full dataset runner is not implemented")
    output_path = arguments.output.resolve()
    if not output_path.is_relative_to((BACKEND_DIRECTORY / "evals" / "reports").resolve()):
        parser.error("pilot output must be written under backend/evals/reports")
    results = run_pilot(output_path)
    for result in results:
        print(
            json.dumps(
                {
                    "case_id": result.case_id,
                    "passed": result.passed,
                    "observed_mode": result.observed_mode,
                    "failed_assertions": [item.value for item in result.failed_assertions],
                    "active_run_seconds": result.active_run_seconds,
                    "reset_seconds": result.reset_seconds,
                },
                sort_keys=True,
            )
        )
    print(f"results_file={output_path}")
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
