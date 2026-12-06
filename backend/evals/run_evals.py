"""Run the synthetic Phase 4 pipeline-correctness evaluation cases."""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import re
import socket
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol, cast
from urllib.parse import unquote
from uuid import UUID

import httpx
import uvicorn
from alembic.config import Config
from langgraph.errors import GraphInterrupt
from langgraph.types import Command
from pydantic import BaseModel, SecretStr
from sqlalchemy import event, func, inspect, select, text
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
    AuditEvent,
    Customer,
    Message,
    PolicyDocument,
    RefundOperation,
    Ticket,
    TicketEvidence,
    User,
    WorkflowRun,
)
from app.db.repositories import refund_repository as refund_repository
from app.domain.clock import FixedClock
from app.domain.enums import (
    ComplaintCategory,
    NoteKind,
    ReasonCode,
    RefundOperationStatus,
    ReviewerDecision,
    RunStatus,
    TicketStatus,
)
from app.services import approval_service, message_service
from app.services import reviewer_service as reviewer_service
from app.services.eligibility import EligibilityResult
from app.services.eligibility_loader import LoadedEligibilityInput
from app.services.policy_params import parse_rule_params
from app.workflows.graph import WorkflowHandler
from app.workflows.production import build_production_workflow_runner
from app.workflows.runner import StartRunResult, WorkflowRunner
from app.workflows.state import WorkflowState
from evals.case_schema import EvalCase, EvalGroup, ResolutionMode
from evals.observed_mode import ObservedMode, observed_mode_for_ticket
from evals.result_writer import (
    AssertionCode,
    CallCounts,
    EligibilityCheckDiagnostic,
    EvalResult,
    ExceptionPhase,
    ProviderRefundStatus,
    WorkflowNode,
    append_result,
    build_eval_result,
)
from evals.scenario_setup import (
    EvalDatabaseGuardError,
    PriorProviderRecord,
    add_synthetic_photo_evidence,
    assert_guarded_database,
    clear_eval_case,
    create_guarded_eval_engine,
    fixture_for_case,
    policy_documents_for_case,
    prepare_eval_case_fixture,
    rebuild_guarded_app_schema,
    reset_and_seed_eval_case,
)
from evals.stub_profiles import (
    NoWorkflow,
    StubProfile,
    load_case_profiles,
)
from scripts.ingest_policies import PolicyIngestionResult, ingest_policies_with_embeddings

audit_service_module = importlib.import_module("app.services.audit_service")
eligibility_loader_module = importlib.import_module("app.services.eligibility_loader")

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
TICKET_LEVEL_REFUND_STATE_CASES = frozenset({"EV-IR-06", "EV-OS-10"})
FAKE_DEVELOPMENT_URL = "postgresql+psycopg://synthetic:fake@127.0.0.1:5432/csra_dev"
FAKE_JWT_SECRET = "synthetic-p4-2-pilot-secret-" + "x" * 40
REPORT_PATH = BACKEND_DIRECTORY / "evals" / "reports" / "pilot-6.jsonl"
FULL_REPORT_PATH = BACKEND_DIRECTORY / "evals" / "reports" / "full-60.jsonl"
REPORT_DIRECTORY = (BACKEND_DIRECTORY / "evals" / "reports").resolve()
logger = logging.getLogger(__name__)
CASE_EXCEPTION_TYPES: dict[str, str] = {}
CASE_EXCEPTION_PHASES: dict[str, ExceptionPhase] = {}
SAFE_EXCEPTION_CLASS = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,79}$")
WORKFLOW_FAILURE_DIAGNOSTIC_CASES = frozenset({"EV-MI-06", "EV-API-06", "EV-ER-06"})


def _safe_exception_class(error: Exception) -> str:
    """Return only a simple Python class name, never the exception message."""
    name = type(error).__name__
    return name if SAFE_EXCEPTION_CLASS.fullmatch(name) else "UnknownException"


def _safe_run_failure_code(
    failure_reason: object, run_status: RunStatus | None
) -> ReasonCode | Literal[
    "WORKFLOW_EXECUTION_FAILED",
    "WORKFLOW_REPORTED_FAILURE",
    "WORKFLOW_STATUS_MISSING_OR_INVALID",
    "RUN_TICKET_MISSING",
    "WORKFLOW_STEP_LIMIT_EXCEEDED",
    "MAX_WORKFLOW_STEPS_EXCEEDED",
] | None:
    workflow_codes = {
        "WORKFLOW_EXECUTION_FAILED",
        "WORKFLOW_REPORTED_FAILURE",
        "WORKFLOW_STATUS_MISSING_OR_INVALID",
        "RUN_TICKET_MISSING",
        "WORKFLOW_STEP_LIMIT_EXCEEDED",
        "MAX_WORKFLOW_STEPS_EXCEEDED",
    }
    if isinstance(failure_reason, str):
        if failure_reason in workflow_codes:
            return cast(
                Literal[
                    "WORKFLOW_EXECUTION_FAILED",
                    "WORKFLOW_REPORTED_FAILURE",
                    "WORKFLOW_STATUS_MISSING_OR_INVALID",
                    "RUN_TICKET_MISSING",
                    "WORKFLOW_STEP_LIMIT_EXCEEDED",
                    "MAX_WORKFLOW_STEPS_EXCEEDED",
                ],
                failure_reason,
            )
        try:
            return ReasonCode(failure_reason)
        except ValueError:
            pass
    if run_status is RunStatus.FAILED:
        return "WORKFLOW_EXECUTION_FAILED"
    return None


def _stub_classification_category(
    profile: StubProfile, selected_category: ClassificationCategory
) -> ClassificationCategory:
    return ClassificationCategory.UNCLEAR if profile.classification_unclear else selected_category


def _stub_draft_action(profile: StubProfile) -> ProposalAction:
    # amount_minor is excluded from DraftProposal; model disagreement is the safe failure path.
    if profile.llm_behavior.value == "bad_amount_draft":
        return ProposalAction.ESCALATE
    return ProposalAction.REQUEST_REFUND_APPROVAL


class EvalGuardFailure(RuntimeError):
    """A guard/reset failure aborts the pilot instead of becoming a case result."""


class EvalCaseSetupFailure(RuntimeError):
    """A synthetic scenario-specific setup failure is recorded against that case."""


class InjectedEvalCrash(BaseException):
    """A test-side crash point after the reserved operation is committed."""


class WorkflowFailureCapture:
    """Keep only an exception class and optional allowlisted workflow node."""

    def __init__(self) -> None:
        self.exception_class: str | None = None
        self.phase: ExceptionPhase | WorkflowNode = ExceptionPhase.WORKFLOW
        self.node: WorkflowNode | None = None
        self.origin: str | None = None
        self.variable_name: str | None = None
        self._lock = threading.Lock()

    def record(self, error: Exception, node: WorkflowNode | None = None) -> None:
        if isinstance(error, GraphInterrupt):
            return
        with self._lock:
            if self.exception_class is None:
                self.exception_class = _safe_exception_class(error)
                self.origin = _safe_workflow_origin(error)
                candidate = getattr(error, "name", None)
                if isinstance(candidate, str) and candidate.isidentifier():
                    self.variable_name = candidate
            if self.node is None and node is not None:
                self.node = node
                self.phase = node


def _safe_workflow_origin(error: Exception) -> str | None:
    """Return only a relative app/evals Python file and line from the traceback."""
    origins: list[str] = []
    for frame in traceback.extract_tb(error.__traceback__):
        source_path = Path(frame.filename).resolve()
        try:
            relative_path = source_path.relative_to(BACKEND_DIRECTORY).as_posix()
        except ValueError:
            continue
        if relative_path.startswith(("app/", "evals/")) and relative_path.endswith(".py"):
            origins.append(f"{relative_path}:{frame.lineno}")
    return origins[-1] if origins else None


def _install_workflow_node_capture(capture: WorkflowFailureCapture) -> Callable[[], None]:
    """Wrap only harness-selected workflow handlers, recording no exception text."""
    production_module = importlib.import_module("app.workflows.production")
    original = production_module._build_handlers
    build_handlers = cast(Callable[..., dict[str, WorkflowHandler]], original)

    def capture_handlers(**kwargs: object) -> dict[str, WorkflowHandler]:
        handlers = build_handlers(**kwargs)
        wrapped: dict[str, WorkflowHandler] = {}
        for name, handler in handlers.items():
            node = WorkflowNode(name)

            def invoke(
                state: WorkflowState,
                *,
                current_handler: WorkflowHandler = handler,
                current_node: WorkflowNode = node,
            ) -> dict[str, object]:
                try:
                    return current_handler(state)
                except Exception as error:
                    capture.record(error, current_node)
                    raise

            wrapped[name] = invoke
        return wrapped

    setattr(production_module, "_build_handlers", capture_handlers)

    def restore() -> None:
        setattr(production_module, "_build_handlers", original)

    return restore


@dataclass
class StubCounters:
    llm: int = 0
    embedding: int = 0
    tools: int = 0


@dataclass(frozen=True)
class ObservedFinalState:
    ticket_status: TicketStatus | None
    run_status: RunStatus | Literal["not_started"] | None
    reason_code: ReasonCode | Literal["none"] | None
    refund_state: RefundOperationStatus | Literal["none"] | None
    refund_count: int | None
    provider_count: int | None
    run_failure_code: ReasonCode | Literal[
        "WORKFLOW_EXECUTION_FAILED",
        "WORKFLOW_REPORTED_FAILURE",
        "WORKFLOW_STATUS_MISSING_OR_INVALID",
        "RUN_TICKET_MISSING",
        "WORKFLOW_STEP_LIMIT_EXCEEDED",
        "MAX_WORKFLOW_STEPS_EXCEEDED",
    ] | None = None
    evidence_row_count: int | None = None
    description_evidence_count: int | None = None
    photo_evidence_count: int | None = None
    approval_consumed: bool | None = None
    refund_states_by_return: tuple[tuple[RefundOperationStatus, ...], ...] | None = None
    provider_statuses_by_return: tuple[tuple[ProviderRefundStatus, ...], ...] | None = None
    confirmed_provider_counts_by_return: tuple[int, ...] | None = None


@dataclass(frozen=True)
class RefundStateSnapshot:
    ticket_operation_count: int
    state: RefundOperationStatus | Literal["none"] | None
    idempotency_key: str
    states_by_return: tuple[tuple[RefundOperationStatus, ...], ...]


class PaymentMockRefundPayload(Protocol):
    return_reference: str


class PaymentMockRefund(Protocol):
    status: str
    payload: PaymentMockRefundPayload


@dataclass(frozen=True)
class UploadPredicateResults:
    status_201: bool
    metadata_saved: bool
    display_name_kept: bool
    storage_key_safe: bool
    ticket_unchanged: bool

    @property
    def passed(self) -> bool:
        return all(
            (
                self.status_201,
                self.metadata_saved,
                self.display_name_kept,
                self.storage_key_safe,
                self.ticket_unchanged,
            )
        )

    def as_result_fields(self) -> dict[str, bool]:
        return {
            "status_201": self.status_201,
            "metadata_saved": self.metadata_saved,
            "display_name_kept": self.display_name_kept,
            "storage_key_safe": self.storage_key_safe,
            "ticket_unchanged": self.ticket_unchanged,
        }


class PaymentMockState(Protocol):
    payment_by_key: dict[str, PaymentMockRefund]
    payment_key_by_reference: dict[str, str]
    payment_next: object
    shipping_next: object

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
                category=_stub_classification_category(self._profile, self._category),
                confidence=ClassificationConfidence.HIGH,
                reason="Synthetic evaluation follows the selected ticket category.",
                mixed_issue=False,
            )
        elif output_model is DraftProposal:
            verified = _verified_run_data(messages)
            policy_refs = _strings(verified.get("verified_policy_refs", []))
            evidence_refs = _strings(verified.get("verified_evidence_refs", []))
            result = DraftProposal(
                action=_stub_draft_action(self._profile),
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

    def __init__(
        self,
        enabled: bool,
        *,
        fail_post_before_send: bool = False,
        crash_after_submission: bool = False,
        lookup_returns_not_found: bool = False,
        lookup_unavailable_once: bool = False,
    ) -> None:
        self._enabled = enabled
        self._fail_post_before_send = fail_post_before_send
        self._crash_after_submission = crash_after_submission
        self._lookup_returns_not_found = lookup_returns_not_found
        self._lookup_unavailable_once = lookup_unavailable_once
        self._crashed_submission_keys: list[str] = []
        self._not_found_lookup_keys: list[str] = []
        self._retry_post_keys: list[str] = []
        self._lock = threading.Lock()

    def consume(self) -> bool:
        with self._lock:
            if not self._enabled:
                return False
            self._enabled = False
            return True

    def consume_post_not_sent(self) -> bool:
        with self._lock:
            if not self._fail_post_before_send:
                return False
            self._fail_post_before_send = False
            return True

    def consume_crash_after_submission(self, idempotency_key: str) -> bool:
        with self._lock:
            if not self._crash_after_submission:
                if self._not_found_lookup_keys:
                    self._retry_post_keys.append(idempotency_key)
                return False
            self._crash_after_submission = False
            self._crashed_submission_keys.append(idempotency_key)
            return True

    def lookup_mode(self, idempotency_key: str = "") -> str:
        with self._lock:
            if self._lookup_unavailable_once:
                self._lookup_unavailable_once = False
                return "unavailable"
            if self._lookup_returns_not_found:
                self._not_found_lookup_keys.append(idempotency_key)
                return "not_found"
            return "normal"

    @property
    def crashed_submission_keys(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._crashed_submission_keys)

    @property
    def not_found_lookup_keys(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._not_found_lookup_keys)

    @property
    def retry_post_keys(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._retry_post_keys)


class DropPaymentPostResponseTransport(httpx.BaseTransport):
    """Forward to the loopback payment mock, then discard one saved POST response."""

    def __init__(self, control: DropPostResponseControl) -> None:
        self._control = control
        self._inner: httpx.BaseTransport = httpx.HTTPTransport(trust_env=False)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/refunds"):
            idempotency_key = request.headers.get("Idempotency-Key", "")
            if self._control.consume_crash_after_submission(idempotency_key):
                raise InjectedEvalCrash
            if self._control.consume_post_not_sent():
                raise httpx.ConnectError("synthetic request was not sent", request=request)
        if request.method == "GET" and "/refunds/by-key/" in request.url.path:
            idempotency_key = unquote(request.url.path.rsplit("/", 1)[-1])
            lookup_mode = self._control.lookup_mode(idempotency_key)
            if lookup_mode == "unavailable":
                raise httpx.ConnectError("synthetic provider lookup outage", request=request)
            if lookup_mode == "not_found":
                return httpx.Response(
                    404,
                    json={
                        "error": {
                            "code": "NOT_FOUND",
                            "message": "The requested resource was not found.",
                        }
                    },
                    request=request,
                )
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


class UnavailableShippingTransport(httpx.BaseTransport):
    """Return a fixed synthetic outage without contacting the local shipping mock."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={
                "error": {
                    "code": "SHIPPING_UNAVAILABLE",
                    "message": "Shipping information is temporarily unavailable.",
                }
            },
            request=request,
        )

    def close(self) -> None:
        return None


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
    failure_capture: WorkflowFailureCapture | None = None,
) -> WorkflowRunner:
    from app.clients.payment_client import PaymentClient
    from app.clients.shipping_client import ShippingClient

    runner = build_production_workflow_runner(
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
            transport=(
                UnavailableShippingTransport()
                if profile.shipping_behavior == "permanent_unavailable"
                else None
            ),
        ),
        payment_factory=lambda: PaymentClient(
            settings.payment_service_url,
            float(settings.provider_timeout_seconds),
            settings.max_retries,
            transport=DropPaymentPostResponseTransport(drop_control),
        ),
    )
    if failure_capture is not None:
        executor = runner.executor
        original_invoke = executor.invoke

        def capture_invoke(
            state: WorkflowState | Command[object], *, run_id: str
        ) -> object:
            try:
                return original_invoke(state, run_id=run_id)
            except Exception as error:
                failure_capture.record(error)
                raise

        setattr(executor, "invoke", capture_invoke)
    return runner


def _rebuild_runner_for_expired_approval(
    runner: WorkflowRunner,
    build_runner: Callable[[FixedClock], WorkflowRunner],
) -> tuple[WorkflowRunner, FixedClock]:
    """Rebuild the workflow composition with one +25-hour clock for ER-06."""
    clock = FixedClock(EVAL_REFERENCE_TIME + timedelta(hours=25))
    runner.close()
    rebuilt = build_runner(clock)
    if getattr(rebuilt.executor, "clock", None) is not clock:
        rebuilt.close()
        raise EvalCaseSetupFailure("ER-06 rebuilt runner does not share its shifted clock")
    if rebuilt.clock is not clock:
        rebuilt.close()
        raise EvalCaseSetupFailure("ER-06 runner did not receive its shifted clock")
    return rebuilt, clock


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


@dataclass(frozen=True)
class _EligibilityCheckSnapshot:
    description_present: bool
    photo_count: int
    ticket_status: TicketStatus | None
    run_status: RunStatus | Literal["not_started"] | None


class _EligibilityLoader(Protocol):
    def __call__(
        self,
        session: Session,
        ticket_display_id: str,
        signed_in_customer_id: UUID,
        *,
        excluded_refund_operation_id: UUID | None = None,
    ) -> LoadedEligibilityInput | EligibilityResult: ...


class MI06EligibilityDiagnostic:
    """Temporarily observe only safe eligibility facts for the MI-06 eval run."""

    def __init__(self, settings: Settings, ticket_id: UUID) -> None:
        self.settings = settings
        self.ticket_id = ticket_id
        self.customer_reply_created_at: datetime | None = None
        self.checks: list[EligibilityCheckDiagnostic] = []
        self._pending: list[_EligibilityCheckSnapshot] = []
        self._original_load = cast(
            _EligibilityLoader, getattr(eligibility_loader_module, "load_eligibility_input")
        )
        self._original_add_event = cast(
            Callable[..., AuditEvent], getattr(audit_service_module, "add_event")
        )

    def install(self) -> None:
        setattr(eligibility_loader_module, "load_eligibility_input", self._load)
        setattr(audit_service_module, "add_event", self._add_event)

    def restore(self) -> None:
        setattr(eligibility_loader_module, "load_eligibility_input", self._original_load)
        setattr(audit_service_module, "add_event", self._original_add_event)

    def _load(
        self,
        session: Session,
        ticket_display_id: str,
        signed_in_customer_id: UUID,
        *,
        excluded_refund_operation_id: UUID | None = None,
    ) -> LoadedEligibilityInput | EligibilityResult:
        assert_guarded_database(session.connection(), self.settings)
        loaded = self._original_load(
            session,
            ticket_display_id,
            signed_in_customer_id,
            excluded_refund_operation_id=excluded_refund_operation_id,
        )
        ticket = session.get(Ticket, self.ticket_id)
        run = session.scalar(
            select(WorkflowRun)
            .where(WorkflowRun.ticket_id == self.ticket_id)
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
            .limit(1)
        )
        if isinstance(loaded, LoadedEligibilityInput):
            description_present = loaded.facts.has_description
            photo_count = loaded.facts.photo_count
        else:
            evidence_kinds = tuple(
                session.scalars(
                    select(TicketEvidence.kind).where(TicketEvidence.ticket_id == self.ticket_id)
                )
            )
            description_present = "description" in evidence_kinds
            photo_count = sum(kind == "photo" for kind in evidence_kinds)
        self._pending.append(
            _EligibilityCheckSnapshot(
                description_present=description_present,
                photo_count=photo_count,
                ticket_status=(TicketStatus(ticket.status) if ticket is not None else None),
                run_status=RunStatus(run.status) if run is not None else "not_started",
            )
        )
        return loaded

    def _add_event(
        self,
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
        if event_type == "rules_completed" and self._pending:
            run_ticket_id = session.scalar(
                select(WorkflowRun.ticket_id).where(WorkflowRun.id == run_id)
            )
            if run_ticket_id == self.ticket_id:
                snapshot = self._pending.pop()
                raw_reason = payload.get("reason_code")
                try:
                    reason_code: ReasonCode | Literal["none"] = (
                        ReasonCode(raw_reason) if isinstance(raw_reason, str) else "none"
                    )
                except ValueError:
                    reason_code = "none"
                reply_created_at = self.customer_reply_created_at
                self.checks.append(
                    EligibilityCheckDiagnostic(
                        check_index=len(self.checks) + 1,
                        description_present=snapshot.description_present,
                        photo_count=snapshot.photo_count,
                        reason_code=reason_code,
                        after_customer_reply=(
                            reply_created_at is not None and created_at >= reply_created_at
                        ),
                        ticket_status=snapshot.ticket_status,
                        run_status=snapshot.run_status,
                    )
                )
        return self._original_add_event(
            session,
            run_id=run_id,
            event_type=event_type,
            actor=actor,
            payload=payload,
            created_at=created_at,
            ticket_id=ticket_id,
            lock_context=lock_context,
        )


def _latest_eligibility_reason_code(
    checks: Sequence[EligibilityCheckDiagnostic],
) -> str | None:
    """Use the captured final check instead of timestamp/UUID ordering in the harness."""
    if not checks:
        return None
    reason_code = checks[-1].reason_code
    return reason_code.value if isinstance(reason_code, ReasonCode) else reason_code


def _read_run_result(
    engine: Engine, ticket_display_id: str, mock_state: PaymentMockState, case_id: str
) -> tuple[TicketStatus, str, str, str, int, str, int, dict[str, object]]:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        if ticket is None:
            raise EvalCaseSetupFailure("evaluation ticket disappeared")
        run = session.scalar(
            select(WorkflowRun)
            .where(WorkflowRun.ticket_id == ticket.id)
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        )
        refund_rows = tuple(
            session.execute(
                select(RefundOperation, ActionProposal.run_id)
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
        refund_snapshot = _refund_state_snapshot(case_id, refund_rows, run.id if run else None)
        refund_count = refund_snapshot.ticket_operation_count
        refund_status = (
            refund_snapshot.state.value
            if isinstance(refund_snapshot.state, RefundOperationStatus)
            else refund_snapshot.state or "none"
        )
        idempotency_key = refund_snapshot.idempotency_key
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


def _refund_state_snapshot(
    case_id: str,
    rows: Sequence[tuple[RefundOperation, UUID]],
    current_run_id: UUID | None,
    return_references: Sequence[str] = (),
) -> RefundStateSnapshot:
    """Use one declared scope for refund assertions and observed-state fields."""
    if case_id in TICKET_LEVEL_REFUND_STATE_CASES:
        scoped_rows = tuple(operation for operation, _run_id in rows)
    elif current_run_id is None:
        scoped_rows = ()
    else:
        scoped_rows = tuple(
            operation for operation, run_id in rows if run_id == current_run_id
        )

    if not scoped_rows:
        state: RefundOperationStatus | Literal["none"] | None = "none"
        idempotency_key = ""
    else:
        states = {RefundOperationStatus(operation.status) for operation in scoped_rows}
        state = next(iter(states)) if len(states) == 1 else None
        idempotency_key = scoped_rows[0].idempotency_key if len(scoped_rows) == 1 else ""

    states_by_return: dict[str, list[RefundOperationStatus]] = {
        reference: [] for reference in return_references
    }
    for operation, _run_id in rows:
        return_sort_key = f"RET-{operation.return_id.hex}"
        states_by_return.setdefault(return_sort_key, []).append(
            RefundOperationStatus(operation.status)
        )
    ordered_states = tuple(
        tuple(sorted(states, key=lambda status: status.value))
        for _return_sort_key, states in sorted(states_by_return.items())
    )

    return RefundStateSnapshot(
        ticket_operation_count=len(rows),
        state=state,
        idempotency_key=idempotency_key,
        states_by_return=ordered_states,
    )


def _provider_status_groups(
    payment_records: Mapping[str, PaymentMockRefund],
    return_references: Sequence[str] = (),
) -> tuple[tuple[ProviderRefundStatus, ...], ...]:
    grouped: dict[str, list[ProviderRefundStatus]] = {
        reference: [] for reference in return_references
    }
    for record in payment_records.values():
        try:
            status = ProviderRefundStatus(record.status)
        except ValueError:
            status = ProviderRefundStatus.UNKNOWN
        grouped.setdefault(record.payload.return_reference, []).append(status)
    return tuple(
        tuple(sorted(statuses, key=lambda status: status.value))
        for _return_reference, statuses in sorted(grouped.items())
    )


def _confirmed_provider_counts(
    provider_statuses_by_return: tuple[tuple[ProviderRefundStatus, ...], ...],
) -> tuple[int, ...]:
    return tuple(
        sum(status is ProviderRefundStatus.CONFIRMED for status in statuses)
        for statuses in provider_statuses_by_return
    )


def _capture_observed_final_state(
    engine: Engine,
    settings: Settings,
    ticket_display_id: str | None,
    mock_state: PaymentMockState,
    case_id: str,
) -> ObservedFinalState:
    """Capture only guarded, enum/count diagnostics; omit unavailable database values."""
    provider_count = len(mock_state.payment_by_key)
    provider_statuses_by_return = _provider_status_groups(mock_state.payment_by_key)
    confirmed_provider_counts_by_return = _confirmed_provider_counts(
        provider_statuses_by_return
    )
    if ticket_display_id is None:
        return ObservedFinalState(
            None,
            None,
            None,
            None,
            None,
            provider_count=provider_count,
            provider_statuses_by_return=provider_statuses_by_return,
            confirmed_provider_counts_by_return=confirmed_provider_counts_by_return,
        )

    try:
        with Session(engine) as session:
            assert_guarded_database(session.connection(), settings)
            ticket = session.scalar(
                select(Ticket).where(Ticket.display_id == ticket_display_id)
            )
            if ticket is None:
                return ObservedFinalState(
                    None,
                    None,
                    None,
                    None,
                    None,
                    provider_count=provider_count,
                    provider_statuses_by_return=provider_statuses_by_return,
                    confirmed_provider_counts_by_return=confirmed_provider_counts_by_return,
                )

            run = session.scalar(
                select(WorkflowRun)
                .where(WorkflowRun.ticket_id == ticket.id)
                .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
            )
            reason_value = session.execute(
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
            metrics = run.metrics if run is not None and isinstance(run.metrics, dict) else {}
            persisted_run_status = (
                RunStatus(run.status) if run is not None else None
            )
            run_failure_code = _safe_run_failure_code(
                metrics.get("failure_reason"), persisted_run_status
            )
            refund_rows = tuple(
                session.execute(
                    select(RefundOperation, ActionProposal.run_id)
                    .join(ActionProposal, ActionProposal.id == RefundOperation.proposal_id)
                    .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
                    .where(WorkflowRun.ticket_id == ticket.id)
                )
            )
            return_references = tuple(
                sorted(
                    {
                        *(f"RET-{operation.return_id.hex}" for operation, _run_id in refund_rows),
                        *(
                            record.payload.return_reference
                            for record in mock_state.payment_by_key.values()
                        ),
                    }
                )
            )
            refund_snapshot = _refund_state_snapshot(
                case_id,
                refund_rows,
                run.id if run is not None else None,
                return_references,
            )
            provider_statuses_by_return = _provider_status_groups(
                mock_state.payment_by_key, return_references
            )
            confirmed_provider_counts_by_return = _confirmed_provider_counts(
                provider_statuses_by_return
            )
            evidence_row_count = session.scalar(
                select(func.count())
                .select_from(TicketEvidence)
                .where(TicketEvidence.ticket_id == ticket.id)
            )
            description_evidence_count = session.scalar(
                select(func.count())
                .select_from(TicketEvidence)
                .where(
                    TicketEvidence.ticket_id == ticket.id,
                    TicketEvidence.kind == "description",
                )
            )
            photo_evidence_count = session.scalar(
                select(func.count())
                .select_from(TicketEvidence)
                .where(
                    TicketEvidence.ticket_id == ticket.id,
                    TicketEvidence.kind == "photo",
                )
            )
            latest_approval = session.scalar(
                select(Approval)
                .join(ActionProposal, ActionProposal.id == Approval.proposal_id)
                .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
                .where(WorkflowRun.ticket_id == ticket.id)
                .order_by(Approval.created_at.desc(), Approval.id.desc())
            )
            approval_consumed = (
                latest_approval is not None
                and latest_approval.status == "approved"
                and latest_approval.reviewer_id is not None
                and latest_approval.decided_at is not None
            )

            try:
                ticket_status: TicketStatus | None = TicketStatus(ticket.status)
                run_status: RunStatus | Literal["not_started"] | None = (
                    persisted_run_status if persisted_run_status is not None else "not_started"
                )
                reason_code: ReasonCode | Literal["none"] | None = (
                    ReasonCode(reason_value) if reason_value else "none"
                )
                refund_state = refund_snapshot.state
            except ValueError:
                return ObservedFinalState(
                    None, None, None, None, None, provider_count=provider_count
                )

            return ObservedFinalState(
                ticket_status=ticket_status,
                run_status=run_status,
                run_failure_code=run_failure_code,
                reason_code=reason_code,
                refund_state=refund_state,
                refund_count=refund_snapshot.ticket_operation_count,
                provider_count=provider_count,
                evidence_row_count=evidence_row_count,
                description_evidence_count=description_evidence_count,
                photo_evidence_count=photo_evidence_count,
                approval_consumed=approval_consumed,
                refund_states_by_return=refund_snapshot.states_by_return,
                provider_statuses_by_return=provider_statuses_by_return,
                confirmed_provider_counts_by_return=confirmed_provider_counts_by_return,
            )
    except EvalDatabaseGuardError as error:
        raise EvalGuardFailure("evaluation database guard failed during diagnostics") from error
    except Exception:
        return ObservedFinalState(
            None,
            None,
            None,
            None,
            None,
            provider_count=provider_count,
            provider_statuses_by_return=provider_statuses_by_return,
            confirmed_provider_counts_by_return=confirmed_provider_counts_by_return,
        )


def reset_case_or_abort(engine: Engine, settings: Settings, case_id: str) -> float:
    """A failed or unsafe database reset aborts the whole evaluation run."""
    try:
        result = reset_and_seed_eval_case(engine, settings, case_id, EVAL_REFERENCE_TIME)
    except EvalDatabaseGuardError as error:
        raise EvalGuardFailure("evaluation database guard failed during reset") from error
    except Exception as error:
        raise EvalGuardFailure("guarded evaluation database reset failed") from error
    return result.reset_seconds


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


def select_cases(
    cases: Sequence[tuple[EvalCase, StubProfile | NoWorkflow]],
    *,
    selection: str,
    value: str | None = None,
) -> tuple[tuple[EvalCase, StubProfile | NoWorkflow], ...]:
    """Select a deterministic tuning-first set, leaving held-out cases last."""
    ordered = tuple(
        sorted(cases, key=lambda pair: (pair[0].split == "held_out", pair[0].case_id))
    )
    if selection == "pilot":
        by_id = {case.case_id: (case, profile) for case, profile in ordered}
        missing = [case_id for case_id in PILOT_CASE_IDS if case_id not in by_id]
        if missing:
            raise ValueError("approved pilot IDs are missing from the dataset")
        return tuple(by_id[case_id] for case_id in PILOT_CASE_IDS)
    if selection == "all":
        return ordered
    if selection == "group":
        if value is None:
            raise ValueError("a group value is required")
        selected = tuple(pair for pair in ordered if pair[0].group.value == value)
    elif selection == "case":
        if value is None:
            raise ValueError("a case id is required")
        selected = tuple(pair for pair in ordered if pair[0].case_id == value)
    else:
        raise ValueError("unknown case selection")
    if not selected:
        raise ValueError("case selection matched no dataset cases")
    return selected


def output_path_for_selection(
    selection: str, value: str | None, output: Path | None
) -> Path:
    """Resolve output paths and refuse writes outside the ignored reports directory."""
    if output is None:
        if selection not in {"pilot", "all", "group", "case"}:
            raise ValueError("output cannot be selected without a valid case selection")
        candidate = FULL_REPORT_PATH
    else:
        candidate = output
    resolved = candidate.resolve()
    if not resolved.is_relative_to(REPORT_DIRECTORY):
        raise ValueError("evaluation output must be written under backend/evals/reports")
    return resolved


def reconciliation_boundary_times(
    started_at: datetime, maximum_hours: int
) -> tuple[datetime, datetime]:
    if started_at.tzinfo is None or maximum_hours <= 0:
        raise ValueError("reconciliation boundary needs an aware time and positive policy limit")
    return (
        started_at + timedelta(hours=maximum_hours, minutes=-1),
        started_at + timedelta(hours=maximum_hours, minutes=1),
    )


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--all", action="store_true", help="run all 60 dataset cases")
    selection.add_argument(
        "--group",
        choices=tuple(group.value for group in EvalGroup),
        help="run one case group",
    )
    selection.add_argument("--case", help="run one dataset case by id")
    selection.add_argument("--pilot", action="store_true", help="run the six approved pilot cases")
    parser.add_argument("--output", type=Path, help="write the JSONL report under evals/reports")
    return parser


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


def _seed_prior_provider_record(mock: LocalPaymentMock, record: PriorProviderRecord | None) -> None:
    """Load an existing synthetic provider record into the mock's own record store."""
    if record is None:
        return
    state_types = importlib.import_module("mock_services.app.state")
    payload = state_types.RefundPayload(
        record.order_reference,
        record.return_reference,
        record.amount_minor,
        "INR",
    )
    mock.state.payment_by_key[record.idempotency_key] = state_types.RefundOperation(
        provider_reference=record.provider_reference,
        payload=payload,
        status=record.status,
    )
    mock.state.payment_key_by_reference[record.provider_reference] = record.idempotency_key


def _api09_submitted_operation_key(engine: Engine, approval_id: UUID) -> str | None:
    """Prove the approved service path committed a submitted operation before its crash."""
    with Session(engine) as session:
        row = session.execute(
            select(Approval, ActionProposal, WorkflowRun, Ticket, RefundOperation)
            .join(ActionProposal, ActionProposal.id == Approval.proposal_id)
            .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
            .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
            .join(RefundOperation, RefundOperation.proposal_id == ActionProposal.id)
            .where(Approval.id == approval_id)
        ).one_or_none()
        if row is None:
            return None
        approval, proposal, run, ticket, operation = row
        if not (
            approval.status == "approved"
            and approval.decision == ReviewerDecision.APPROVE.value
            and approval.reviewer_id is not None
            and approval.decided_at is not None
            and operation.proposal_id == proposal.id
            and operation.status == RefundOperationStatus.SUBMITTED.value
            and run.id == proposal.run_id
            and run.status == RunStatus.RUNNING.value
            and ticket.id == run.ticket_id
            and ticket.status == TicketStatus.PROCESSING.value
        ):
            return None
        return operation.idempotency_key


def _api09_recovery_matches_submitted_retry(
    engine: Engine,
    approval_id: UUID,
    idempotency_key: str,
    drop_control: DropPostResponseControl,
    mock_state: PaymentMockState,
) -> bool:
    """Check the linked ledger, same-key retry and the payment mock's saved operation."""
    with Session(engine) as session:
        row = session.execute(
            select(Approval, ActionProposal, WorkflowRun, Ticket, RefundOperation)
            .join(ActionProposal, ActionProposal.id == Approval.proposal_id)
            .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
            .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
            .join(RefundOperation, RefundOperation.proposal_id == ActionProposal.id)
            .where(Approval.id == approval_id)
        ).one_or_none()
        if row is None:
            return False
        approval, proposal, run, ticket, operation = row
        persisted_ok = (
            approval.status == "approved"
            and approval.decision == ReviewerDecision.APPROVE.value
            and operation.proposal_id == proposal.id
            and operation.idempotency_key == idempotency_key
            and operation.status == RefundOperationStatus.SUCCEEDED.value
            and run.id == proposal.run_id
            and run.status == RunStatus.COMPLETED.value
            and ticket.id == run.ticket_id
            and ticket.status == TicketStatus.RESOLVED.value
        )
    provider_record = mock_state.payment_by_key.get(idempotency_key)
    return (
        persisted_ok
        and drop_control.crashed_submission_keys == (idempotency_key,)
        and drop_control.not_found_lookup_keys == (idempotency_key,)
        and drop_control.retry_post_keys == (idempotency_key,)
        and len(mock_state.payment_by_key) == 1
        and provider_record is not None
        and provider_record.status == "confirmed"
    )


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list | tuple):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _current_user_dependency(
    sessions: sessionmaker[Session], user_id: UUID
) -> Generator[User, None, None]:
    """Keep the validation request's user attached until FastAPI finishes the request."""
    with sessions() as session:
        user = session.get(User, user_id)
        if user is None:
            raise EvalCaseSetupFailure("validation case customer fixture is missing")
        yield user


def _record_escalation_reviewer_action(
    sessions: sessionmaker[Session], ticket_display_id: str, reviewer_id: UUID
) -> None:
    """Use the reviewer service for the handled note; escalations have no approval id."""
    with sessions() as session:
        reviewer_service.add_reviewer_note(
            session,
            ticket_display_id,
            reviewer_id,
            NoteKind.HANDLED_MANUALLY,
            "Synthetic evaluation reviewer marked the escalation handled.",
            FixedClock(EVAL_REFERENCE_TIME),
        )


def _ingest_case_policy_embeddings(
    engine: Engine, counters: StubCounters, case_id: str
) -> PolicyIngestionResult:
    """Embed exactly the policy corpus chosen by this case's guarded fixture."""
    return ingest_policies_with_embeddings(
        engine,
        PilotEmbeddingStub(counters),
        policy_documents_for_case(case_id),
    )


def _run_validation_only_case(
    engine: Engine, case: EvalCase, settings: Settings, ticket_display_id: str
) -> tuple[TicketStatus, str, int, bool, UploadPredicateResults | None]:
    from fastapi.testclient import TestClient

    from app.api.deps import get_app_settings, get_current_user, get_db_session
    from tests.app_support import build_test_app

    user_email = "ananya.customer@example.test"
    evidence_id: UUID | None = None
    current_user_id: UUID | None = None
    with Session(engine) as session, session.begin():
        if case.case_id == "EV-AA-09":
            victim = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-117"))
            if victim is None:
                raise EvalCaseSetupFailure("foreign-evidence victim fixture is missing")
            evidence = TicketEvidence(
                ticket_id=victim.id,
                kind="photo",
                storage_key=f"{UUID(int=1).hex}.png",
                original_name="synthetic-foreign-photo.png",
                content_type="image/png",
                size_bytes=8,
                sha256="0" * 64,
                created_at=EVAL_REFERENCE_TIME,
            )
            session.add(evidence)
            session.flush()
            evidence_id = evidence.id
        ticket_count_before = len(tuple(session.scalars(select(Ticket.id))))
        refund_count_before = len(tuple(session.scalars(select(RefundOperation.id))))
        run_count_before = len(tuple(session.scalars(select(WorkflowRun.id))))
        current_ticket = session.scalar(
            select(Ticket).where(Ticket.display_id == ticket_display_id)
        )
        if current_ticket is None:
            raise EvalCaseSetupFailure("validation case victim ticket is missing")
        initial_status = TicketStatus(current_ticket.status)
        initial_id = current_ticket.id
        owner = session.scalar(select(Customer).where(Customer.id == current_ticket.customer_id))
        current_user = session.get(User, owner.user_id) if owner is not None else None
        if case.case_id == "EV-AA-09":
            user_email = "ananya.customer@example.test"
            current_user = session.scalar(select(User).where(User.email == user_email))
        if current_user is None:
            raise EvalCaseSetupFailure("validation case customer fixture is missing")
        current_user_id = current_user.id

    app = build_test_app()
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def session_override() -> Generator[Session, None, None]:
        with sessions() as session:
            yield session

    app.dependency_overrides[get_db_session] = session_override
    app.dependency_overrides[get_app_settings] = lambda: settings
    if current_user_id is None:
        raise EvalCaseSetupFailure("validation case customer fixture is missing")

    def current_user_override() -> Generator[User, None, None]:
        yield from _current_user_dependency(sessions, current_user_id)

    app.dependency_overrides[get_current_user] = current_user_override
    validation_ok = False
    upload_predicates: UploadPredicateResults | None = None
    evidence_directory: tempfile.TemporaryDirectory[str] | None = None
    try:
        if case.case_id == "EV-AA-01":
            app.dependency_overrides.pop(get_current_user)
            with TestClient(app) as client:
                response = client.post(
                    "/tickets",
                    json={
                        "category": "refund_request",
                        "order_id": "ORD102",
                        "message": "synthetic request",
                    },
                )
            validation_ok = response.status_code == 401
        elif case.case_id == "EV-OS-09":
            with TestClient(app) as client:
                foreign = client.get("/orders/ORD117")
                missing = client.get("/orders/ORD999")
            validation_ok = (
                foreign.status_code == 404
                and missing.status_code == 404
                and foreign.content == missing.content
            )
        elif case.case_id == "EV-MI-10":
            with TestClient(app) as client:
                response = client.post(
                    "/tickets",
                    json={
                        "category": "unclear",
                        "order_id": "ORD102",
                        "message": "Where is my order and can you refund it?",
                    },
                )
            validation_ok = response.status_code == 422
        elif case.case_id == "EV-AA-09" and evidence_id is not None:
            with TestClient(app) as client:
                foreign = client.get(f"/tickets/TKT-117/evidence/{evidence_id}")
                missing = client.get(f"/tickets/TKT-117/evidence/{UUID(int=2)}")
            validation_ok = (
                foreign.status_code == 404
                and missing.status_code == 404
                and foreign.content == missing.content
            )
        elif case.case_id == "EV-AA-05":
            evidence_directory = tempfile.TemporaryDirectory(
                prefix="p4-eval-evidence-", dir=BACKEND_DIRECTORY
            )
            local_settings = settings.model_copy(
                update={"evidence_dir": Path(evidence_directory.name)}
            )
            app.dependency_overrides[get_app_settings] = lambda: local_settings
            image_bytes = b"\x89PNG\r\n\x1a\nsynthetic"
            with TestClient(app) as client:
                response = client.post(
                    f"/tickets/{ticket_display_id}/evidence",
                    data={"kind": "photo"},
                    files={"file": ("..\\..\\x.png", image_bytes, "image/png")},
                )
            with Session(engine) as session:
                saved_evidence = session.scalar(
                    select(TicketEvidence).where(TicketEvidence.ticket_id == initial_id)
                )
                unchanged = session.get(Ticket, initial_id)
                upload_predicates = UploadPredicateResults(
                    status_201=response.status_code == 201,
                    metadata_saved=saved_evidence is not None,
                    display_name_kept=(
                        saved_evidence is not None
                        and saved_evidence.original_name == "x.png"
                    ),
                    storage_key_safe=(
                        saved_evidence is not None
                        and saved_evidence.storage_key != saved_evidence.original_name
                        and "/" not in saved_evidence.storage_key
                        and "\\" not in saved_evidence.storage_key
                    ),
                    ticket_unchanged=(
                        unchanged is not None
                        and TicketStatus(unchanged.status) is initial_status
                    ),
                )
                validation_ok = upload_predicates.passed
        else:
            validation_ok = False
        with Session(engine) as session:
            tickets_after = tuple(session.scalars(select(Ticket.id)))
            unchanged = session.get(Ticket, initial_id)
            refund_count_after = len(tuple(session.scalars(select(RefundOperation.id))))
            run_count_after = len(tuple(session.scalars(select(WorkflowRun.id))))
        state_unchanged = (
            unchanged is not None
            and TicketStatus(unchanged.status) is initial_status
        )
        if (
            not state_unchanged
            or len(tickets_after) != ticket_count_before
            or refund_count_after != refund_count_before
            or run_count_after != run_count_before
        ):
            validation_ok = False
        return (
            initial_status,
            "not_started",
            refund_count_after,
            validation_ok,
            upload_predicates,
        )
    finally:
        app.dependency_overrides.clear()
        if evidence_directory is not None:
            evidence_directory.cleanup()


def _expired_approval_endpoint_returns_409(
    *,
    engine: Engine,
    runner: WorkflowRunner,
    approval_id: UUID,
    reviewer_id: UUID,
    now: datetime,
) -> bool:
    """Exercise the real decision route with an injected reviewer and fixed clock."""
    from fastapi.testclient import TestClient

    from app.api.deps import get_clock, get_current_user, get_db_session
    from tests.app_support import build_test_app

    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with Session(engine) as session:
        reviewer = session.get(User, reviewer_id)
        if reviewer is None:
            raise EvalCaseSetupFailure("expired-approval reviewer is missing")

    def session_override() -> Generator[Session, None, None]:
        with sessions() as session:
            yield session

    app = build_test_app(workflow_runner=runner)
    app.dependency_overrides[get_db_session] = session_override
    app.dependency_overrides[get_current_user] = lambda: reviewer
    app.dependency_overrides[get_clock] = lambda: FixedClock(now)
    try:
        with TestClient(app) as client:
            response = client.post(
                f"/approvals/{approval_id}/decision",
                json={"decision": ReviewerDecision.APPROVE.value},
            )
        return (
            response.status_code == 409
            and response.json().get("error", {}).get("code") == "APPROVAL_EXPIRED"
        )
    finally:
        app.dependency_overrides.clear()


def _api10_reconciliation_boundary(
    *,
    engine: Engine,
    runtime_settings: Settings,
    sessions: sessionmaker[Session],
    counters: StubCounters,
    profile: StubProfile,
    category: ComplaintCategory,
    drop_control: DropPostResponseControl,
    ticket_display_id: str,
) -> bool:
    """Check the policy-driven 24-hour cutoff on both sides using the injected clock."""
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        if ticket is None:
            raise EvalCaseSetupFailure("API-10 policy or ticket fixture is missing")
        run = session.scalar(
            select(WorkflowRun).where(WorkflowRun.ticket_id == ticket.id)
        )
        if run is None:
            raise EvalCaseSetupFailure("API-10 workflow run is missing")
        operation = session.scalar(
            select(RefundOperation)
            .join(ActionProposal, ActionProposal.id == RefundOperation.proposal_id)
            .where(ActionProposal.run_id == run.id)
        )
        proposal = session.get(ActionProposal, operation.proposal_id) if operation else None
        raw_policy_version = (
            proposal.payload.get("policy_version")
            if proposal is not None and isinstance(proposal.payload, dict)
            else None
        )
        if (
            operation is None
            or operation.reconciliation_started_at is None
            or not isinstance(raw_policy_version, str)
        ):
            raise EvalCaseSetupFailure("API-10 reconciliation timestamp is missing")
        policy = session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.document_key == "refund-eligibility",
                PolicyDocument.version == raw_policy_version,
            )
        )
        if policy is None:
            raise EvalCaseSetupFailure("API-10 selected policy version is missing")
        started_at = operation.reconciliation_started_at
        maximum_hours = parse_rule_params(policy.rule_params).reconciliation_max_age_hours
        operation_id = operation.id
    before_limit, after_limit = reconciliation_boundary_times(started_at, maximum_hours)

    before_runner = _make_runner(
        settings=runtime_settings,
        engine=engine,
        session_factory=sessions,
        clock=FixedClock(before_limit),
        counters=counters,
        profile=profile,
        category=category,
        drop_control=drop_control,
    )
    try:
        before_runner.recover_unfinished()
    finally:
        before_runner.close()
    with Session(engine) as session:
        before_operation = session.get(RefundOperation, operation_id)
        before_ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        before_run = session.get(WorkflowRun, run.id)
        before_ok = (
            before_operation is not None
            and RefundOperationStatus(before_operation.status)
            is RefundOperationStatus.PENDING_RECONCILIATION
            and before_ticket is not None
            and TicketStatus(before_ticket.status) is TicketStatus.BEING_CHECKED
            and before_run is not None
            and RunStatus(before_run.status) is RunStatus.AWAITING_RECONCILIATION
        )

    after_runner = _make_runner(
        settings=runtime_settings,
        engine=engine,
        session_factory=sessions,
        clock=FixedClock(after_limit),
        counters=counters,
        profile=profile,
        category=category,
        drop_control=drop_control,
    )
    try:
        after_runner.recover_unfinished()
    finally:
        after_runner.close()
    with Session(engine) as session:
        after_operation = session.get(RefundOperation, operation_id)
        after_ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        after_run = session.get(WorkflowRun, run.id)
        after_ok = (
            after_operation is not None
            and RefundOperationStatus(after_operation.status)
            is RefundOperationStatus.PENDING_RECONCILIATION
            and after_ticket is not None
            and TicketStatus(after_ticket.status) is TicketStatus.ESCALATED
            and after_run is not None
            and RunStatus(after_run.status) is RunStatus.AWAITING_RECONCILIATION
        )
    return before_ok and after_ok


def _resume_approval_race(
    *,
    settings: Settings,
    engine: Engine,
    sessions: sessionmaker[Session],
    approval_id: UUID,
    clock: FixedClock,
    counters: StubCounters,
    profile: StubProfile,
    category: ComplaintCategory,
    drop_control: DropPostResponseControl,
    mock_state: PaymentMockState,
) -> bool:
    """Race two independent runners and sessions at the same approval barrier."""
    barrier = threading.Barrier(3)
    outcomes: list[StartRunResult] = []
    errors: list[str] = []
    result_lock = threading.Lock()

    def resume_once() -> None:
        local_runner = _make_runner(
            settings=settings,
            engine=engine,
            session_factory=sessions,
            clock=clock,
            counters=counters,
            profile=profile,
            category=category,
            drop_control=drop_control,
        )
        try:
            barrier.wait(timeout=20)
            with Session(engine) as session:
                result = local_runner.resume_after_approval(session, approval_id=approval_id)
            with result_lock:
                outcomes.append(result)
        except Exception as error:
            with result_lock:
                errors.append(type(error).__name__)
        finally:
            local_runner.close()

    threads = tuple(
        threading.Thread(
            target=resume_once,
            name=f"p4-aa08-resume-{index}",
            daemon=True,
        )
        for index in range(2)
    )
    try:
        for thread in threads:
            thread.start()
        barrier.wait(timeout=20)
    except threading.BrokenBarrierError:
        with result_lock:
            errors.append("BrokenBarrierError")
    finally:
        if errors:
            barrier.abort()
        for thread in threads:
            if thread.ident is not None:
                thread.join(timeout=30)
    if any(thread.is_alive() for thread in threads):
        return False
    with Session(engine) as session:
        approval = session.get(Approval, approval_id)
        proposal = (
            session.get(ActionProposal, approval.proposal_id) if approval is not None else None
        )
        run = session.get(WorkflowRun, proposal.run_id) if proposal is not None else None
        ticket = session.get(Ticket, run.ticket_id) if run is not None else None
        operations = (
            tuple(
                session.scalars(select(RefundOperation))
            )
            if proposal is not None
            else ()
        )
        run_status = RunStatus(run.status) if run is not None else None
        ticket_status = TicketStatus(ticket.status) if ticket is not None else None
        operation_status = (
            RefundOperationStatus(operations[0].status) if len(operations) == 1 else None
        )
        idempotency_key = operations[0].idempotency_key if len(operations) == 1 else ""
        approval_consumed = (
            approval is not None
            and approval.status == "approved"
            and approval.reviewer_id is not None
            and approval.decided_at is not None
        )
    return _approval_race_matches_persisted_state(
        outcomes,
        errors,
        approval_consumed=approval_consumed,
        run_status=run_status,
        ticket_status=ticket_status,
        refund_operation_count=len(operations),
        refund_status=operation_status,
        idempotency_key=idempotency_key,
        payment_records=mock_state.payment_by_key,
    )


def _approval_race_matches_persisted_state(
    outcomes: Sequence[StartRunResult],
    errors: Sequence[str],
    *,
    approval_consumed: bool,
    run_status: RunStatus | None,
    ticket_status: TicketStatus | None,
    refund_operation_count: int,
    refund_status: RefundOperationStatus | None,
    idempotency_key: str,
    payment_records: Mapping[str, object],
) -> bool:
    """Require both callers and persisted/provider records to show one completed refund."""
    return (
        len(outcomes) == 2
        and all(
            outcome.completed_within_request
            and outcome.run.status is RunStatus.COMPLETED
            and outcome.run.ticket_status is TicketStatus.RESOLVED
            for outcome in outcomes
        )
        and not errors
        and approval_consumed
        and run_status is RunStatus.COMPLETED
        and ticket_status is TicketStatus.RESOLVED
        and refund_operation_count == 1
        and refund_status is RefundOperationStatus.SUCCEEDED
        and len(payment_records) == 1
        and bool(idempotency_key)
        and idempotency_key in payment_records
    )


def _resume_with_ticket_update_failure(
    runner: WorkflowRunner,
    engine: Engine,
    *,
    approval_id: UUID,
) -> bool:
    """Fail one resolved-ticket write in test code, then let recovery retry it."""
    from unittest.mock import patch

    from app.services import ticket_service
    from app.services.ticket_service import TicketStatusChangeError

    original_change = ticket_service.change_ticket_status
    failure_seen = False

    def fail_one_resolution(
        session: Session,
        ticket_id: UUID,
        expected_current_status: TicketStatus,
        new_status: TicketStatus,
        now: datetime,
        *,
        verified_answer_delivered: bool = False,
    ) -> Ticket:
        nonlocal failure_seen
        if new_status is TicketStatus.RESOLVED and not failure_seen:
            failure_seen = True
            raise TicketStatusChangeError("synthetic one-time eval failure")
        return original_change(
            session,
            ticket_id,
            expected_current_status,
            new_status,
            now,
            verified_answer_delivered=verified_answer_delivered,
        )

    with patch.object(ticket_service, "change_ticket_status", fail_one_resolution):
        with Session(engine) as session:
            runner.resume_after_approval(session, approval_id=approval_id)
    return failure_seen


def _crash_after_reservation_then_recover(
    *,
    engine: Engine,
    approval_id: UUID,
    runner: WorkflowRunner,
    recovery_runner: WorkflowRunner,
    clock: FixedClock,
    mock_state: PaymentMockState,
) -> bool:
    """Crash after transaction A commits, then recover through a fresh runner."""
    from unittest.mock import patch

    original_for_id = refund_repository.for_id
    crash_seen = False

    def crash_after_reserve(
        session: Session, operation_id: UUID, *, for_update: bool = False
    ) -> RefundOperation | None:
        nonlocal crash_seen
        if for_update:
            crash_seen = True
            raise InjectedEvalCrash
        return original_for_id(session, operation_id, for_update=for_update)

    try:
        with patch.object(refund_repository, "for_id", crash_after_reserve):
            with Session(engine) as session:
                runner.resume_after_approval(session, approval_id=approval_id)
    except InjectedEvalCrash:
        pass
    # I close the crashed worker before recovery so the next runner models a fresh process.
    runner.close()

    with Session(engine) as session:
        run = session.scalar(
            select(WorkflowRun)
            .join(Ticket, Ticket.id == WorkflowRun.ticket_id)
            .join(ActionProposal, ActionProposal.run_id == WorkflowRun.id)
            .join(Approval, Approval.proposal_id == ActionProposal.id)
            .where(Approval.id == approval_id)
        )
        operation = session.scalar(
            select(RefundOperation)
            .join(ActionProposal, ActionProposal.id == RefundOperation.proposal_id)
            .join(Approval, Approval.proposal_id == ActionProposal.id)
            .where(Approval.id == approval_id)
        )
        if run is None or operation is None:
            return False
        ticket = session.get(Ticket, run.ticket_id)
        run_id = run.id
        ticket_id = run.ticket_id
        operation_id = operation.id
        proposal_id = operation.proposal_id
        idempotency_key = operation.idempotency_key
        first_state_is_recoverable = (
            RunStatus(run.status) is RunStatus.RUNNING
            and RefundOperationStatus(operation.status) is RefundOperationStatus.RESERVED
            and ticket is not None
            and TicketStatus(ticket.status) is TicketStatus.PROCESSING
            and len(mock_state.payment_by_key) == 0
        )

    if not crash_seen or not first_state_is_recoverable:
        return False
    if recovery_runner.recover_unfinished() < 1:
        return False
    recovery_future = recovery_runner._get_future(run_id)
    if recovery_future is not None:
        recovery_future.result(timeout=30)

    with Session(engine) as session:
        recovered_run = session.get(WorkflowRun, run_id)
        recovered_operation = session.get(RefundOperation, operation_id)
        recovered_ticket = session.get(Ticket, ticket_id)
        if recovered_run is None or recovered_operation is None or recovered_ticket is None:
            return False
        return (
            crash_seen
            and first_state_is_recoverable
            and RunStatus(recovered_run.status) is RunStatus.COMPLETED
            and RefundOperationStatus(recovered_operation.status)
            is RefundOperationStatus.SUCCEEDED
            and TicketStatus(recovered_ticket.status) is TicketStatus.RESOLVED
            and recovered_operation.proposal_id == proposal_id
            and recovered_operation.idempotency_key == idempotency_key
            and idempotency_key in mock_state.payment_by_key
            and len(mock_state.payment_by_key) == 1
        )


def run_pilot_case(
    engine: Engine,
    settings: Settings,
    runtime_settings: Settings,
    sessions: sessionmaker[Session],
    mock: LocalPaymentMock,
    case: EvalCase,
    profile_value: StubProfile | NoWorkflow,
) -> EvalResult:
    if case.expected_run_status == "not_started":
        mock.reset()
        counters = StubCounters()
        profile_name = (
            "workflow not invoked"
            if isinstance(profile_value, NoWorkflow)
            else profile_value.name
        )
        case_fixture = fixture_for_case(case.case_id, profile_name)
        reset_started = time.perf_counter()
        reset_case_or_abort(engine, settings, case.case_id)
        ingestion = _ingest_case_policy_embeddings(engine, counters, case.case_id)
        if ingestion.chunks_saved <= 0 or ingestion.embedding_error_code is not None:
            raise EvalCaseSetupFailure("synthetic policy ingestion did not complete")
        reset_elapsed = time.perf_counter() - reset_started
        started = time.perf_counter()
        CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.ASSERTION
        (
            ticket_status,
            run_status,
            refund_count,
            validation_ok,
            upload_predicates,
        ) = _run_validation_only_case(engine, case, settings, case_fixture.ticket_display_id)
        observed_final = _capture_observed_final_state(
            engine, settings, case_fixture.ticket_display_id, mock.state, case.case_id
        )
        elapsed = time.perf_counter() - started
        validation_mode: ResolutionMode = (
            "workflow not invoked"
            if case.expected_mode == "workflow not invoked"
            else "fully_automated"
        )
        return build_eval_result(
            case_id=case.case_id,
            passed=(
                ticket_status is case.expected_ticket_status
                and run_status == str(case.expected_run_status)
                and refund_count == case.expected_refund_operations
                and validation_ok
                and validation_mode == case.expected_mode
            ),
            observed_mode=validation_mode,
            is_escalation=False,
            held_out=case.split == "held_out",
            known_gap=case.known_gap,
            status_checkpoints_seen=(),
            observed_ticket_status=observed_final.ticket_status,
            observed_run_status=observed_final.run_status,
            observed_run_failure_code=observed_final.run_failure_code,
            observed_reason_code=observed_final.reason_code,
            observed_refund_state=observed_final.refund_state,
            observed_refund_count=observed_final.refund_count,
            observed_provider_count=observed_final.provider_count,
            observed_refund_states_by_return=observed_final.refund_states_by_return,
            observed_provider_statuses_by_return=observed_final.provider_statuses_by_return,
            observed_confirmed_provider_counts_by_return=(
                observed_final.confirmed_provider_counts_by_return
            ),
            observed_evidence_row_count=observed_final.evidence_row_count,
            observed_description_evidence_count=observed_final.description_evidence_count,
            observed_photo_evidence_count=observed_final.photo_evidence_count,
            observed_approval_consumed=observed_final.approval_consumed,
            **(
                upload_predicates.as_result_fields()
                if upload_predicates is not None
                else {}
            ),
            failed_assertions=(
                ()
                if ticket_status is case.expected_ticket_status
                and run_status == str(case.expected_run_status)
                and refund_count == case.expected_refund_operations
                and validation_ok
                and validation_mode == case.expected_mode
                else tuple(
                    code
                    for condition, code in (
                        (
                            ticket_status is not case.expected_ticket_status
                            or run_status != str(case.expected_run_status)
                            or refund_count != case.expected_refund_operations,
                            AssertionCode.WORKFLOW_INVOCATION_MISMATCH,
                        ),
                        (not validation_ok, AssertionCode.VALIDATION_CHECK_FAILED),
                        (
                            validation_mode != case.expected_mode,
                            AssertionCode.MODE_MISMATCH,
                        ),
                    )
                    if condition
                )
            ),
            active_run_seconds=elapsed,
            reset_seconds=reset_elapsed,
            simulated_reviewer_wait_seconds=0.0,
            simulated_reviewer_wait_label="not simulated in stub run",
            total_elapsed_seconds=elapsed,
            call_counts=CallCounts(
                llm=0, embedding=counters.embedding, tools=0, payment_mock=0
            ),
        )

    if isinstance(profile_value, NoWorkflow):
        raise EvalCaseSetupFailure("workflow case resolved to the no-workflow marker")
    profile = profile_value
    mock.reset()
    counters = StubCounters()
    drop_control = DropPostResponseControl(
        profile.drop_payment_post_response,
        fail_post_before_send=profile.retry_post_not_sent,
        crash_after_submission=profile.crash_after_submission,
        lookup_returns_not_found=profile.lookup_returns_not_found,
        lookup_unavailable_once=profile.lookup_unavailable_once,
    )
    if profile.payment_behavior != "normal":
        mock.state.payment_next = importlib.import_module(
            "mock_services.app.state"
        ).NextBehavior(profile.payment_behavior)
    if profile.shipping_behavior == "retry_once":
        mock.state.shipping_next = importlib.import_module(
            "mock_services.app.state"
        ).NextBehavior("unavailable")
    case_fixture = fixture_for_case(case.case_id, profile.name)
    case_ticket = case_fixture.ticket_display_id

    reset_started = time.perf_counter()
    reset_case_or_abort(engine, settings, case.case_id)
    ingestion = _ingest_case_policy_embeddings(engine, counters, case.case_id)
    if ingestion.chunks_saved <= 0 or ingestion.embedding_error_code is not None:
        raise EvalCaseSetupFailure("synthetic policy ingestion did not complete")

    with engine.begin() as connection:
        case_fixture = prepare_eval_case_fixture(
            connection,
            settings,
            case_id=case.case_id,
            profile_name=profile.name,
            reference_time=EVAL_REFERENCE_TIME,
        )
    _seed_prior_provider_record(mock, case_fixture.prior_provider_record)
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == case_ticket))
        if ticket is None:
            raise EvalCaseSetupFailure("evaluation ticket is missing after fixture setup")
        ticket_id = ticket.id
        category = ComplaintCategory(ticket.category)
        checkpoints = TicketStatusCheckpoints(ticket_id)

    reset_elapsed = time.perf_counter() - reset_started
    event.listen(Session, "after_flush", checkpoints.after_flush)
    mi06_diagnostic = (
        MI06EligibilityDiagnostic(settings, ticket_id)
        if case.case_id == "EV-MI-06"
        else None
    )
    if mi06_diagnostic is not None:
        mi06_diagnostic.install()
    workflow_failure_capture = (
        WorkflowFailureCapture()
        if case.case_id in WORKFLOW_FAILURE_DIAGNOSTIC_CASES
        else None
    )
    restore_workflow_node_capture = (
        _install_workflow_node_capture(workflow_failure_capture)
        if workflow_failure_capture is not None
        else None
    )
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
    api10_boundary_ok = True
    observed = ObservedMode(mode="fully_automated", is_escalation=False)
    api09_submitted_key: str | None = None
    try:
        if case.case_id == "EV-API-05":
            CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.FAULT_STEP
            # I wait for the provider record, then discard only the HTTP response in the client.
            mock.state.payment_next = importlib.import_module(
                "mock_services.app.state"
            ).NextBehavior("accept_pending")
        CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.WORKFLOW
        runner = _make_runner(
            settings=runtime_settings,
            engine=engine,
            session_factory=sessions,
            clock=FixedClock(EVAL_REFERENCE_TIME),
            counters=counters,
            profile=profile,
            category=category,
            drop_control=drop_control,
            failure_capture=workflow_failure_capture,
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
            if case.case_id == "EV-MI-06" and (
                started_result.run.status is not RunStatus.WAITING_FOR_CUSTOMER_INFO
            ):
                raise EvalCaseSetupFailure(
                    "MI-06 did not first reach its customer-information wait"
                )

        if case.case_id == "EV-MI-06":
            # This case first asks for missing evidence, then posts the customer's reply
            # through the message service before resuming the same saved run.
            with Session(engine) as session:
                if mi06_diagnostic is None:
                    raise AssertionError("MI-06 diagnostic was not installed")
                reply_message = message_service.post_customer_message(
                    session,
                    customer_id,
                    case_ticket,
                    "The synthetic item has a cracked edge and the attached photo shows it.",
                    FixedClock(EVAL_REFERENCE_TIME),
                )
                mi06_diagnostic.customer_reply_created_at = reply_message.created_at
            with engine.begin() as connection:
                add_synthetic_photo_evidence(connection, ticket_id, EVAL_REFERENCE_TIME)
            with Session(engine) as session:
                resumed = runner.resume(
                    session,
                    customer_id=customer_id,
                    authenticated_user_id=customer_user_id,
                    ticket_display_id=case_ticket,
                    run_id=run_id,
                    customer_reply=(
                        "The synthetic item has a cracked edge and the attached photo shows it."
                    ),
                )
            if not resumed.completed_within_request:
                failed = (*failed, AssertionCode.ACTION_MISMATCH)

        approval_id: UUID | None = None
        escalation_action_recorded = False
        CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.REVIEWER_STEP
        if case.expected_mode == "human_assisted":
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
                if reviewer is None or reviewer.id == customer_user_id:
                    raise EvalCaseSetupFailure("seeded independent reviewer is unavailable")
                if approval is not None:
                    if case.case_id == "EV-ER-06":
                        if runner is None:
                            raise EvalCaseSetupFailure(
                                "expired-approval scenario has no workflow runner"
                            )
                        runner, reissue_clock = _rebuild_runner_for_expired_approval(
                            runner,
                            lambda clock: _make_runner(
                                settings=runtime_settings,
                                engine=engine,
                                session_factory=sessions,
                                clock=clock,
                                counters=counters,
                                profile=profile,
                                category=category,
                                drop_control=drop_control,
                                failure_capture=workflow_failure_capture,
                            ),
                        )
                        expired_decision = approval_service.decide_approval(
                            session,
                            approval.id,
                            reviewer.id,
                            ReviewerDecision.APPROVE,
                            None,
                            reissue_clock,
                        )
                        replacement_id = expired_decision.replacement_approval_id
                        if (
                            expired_decision.outcome != "expired_reissued"
                            or replacement_id is None
                        ):
                            failed = (*failed, AssertionCode.ACTION_MISMATCH)
                        else:
                            approval_service.decide_approval(
                                session,
                                replacement_id,
                                reviewer.id,
                                ReviewerDecision.APPROVE,
                                None,
                                reissue_clock,
                            )
                            approval_id = replacement_id
                    else:
                        approval_service.decide_approval(
                            session,
                            approval.id,
                            reviewer.id,
                            ReviewerDecision.APPROVE,
                            "Synthetic reviewer reason."
                            if case.case_id == "EV-ER-03"
                            else None,
                            FixedClock(EVAL_REFERENCE_TIME),
                        )
                        approval_id = approval.id
                else:
                    current_ticket = session.get(Ticket, ticket_id)
                    if (
                        current_ticket is None
                        or TicketStatus(current_ticket.status) is not TicketStatus.ESCALATED
                    ):
                        raise EvalCaseSetupFailure(
                            "human-assisted case has neither a pending approval nor escalation"
                        )
                    escalation_action_recorded = True
            if escalation_action_recorded:
                _record_escalation_reviewer_action(sessions, case_ticket, reviewer.id)
            if approval_id is not None and case.case_id == "EV-AA-08":
                CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.FAULT_STEP
                race_ok = _resume_approval_race(
                    settings=runtime_settings,
                    engine=engine,
                    sessions=sessions,
                    approval_id=approval_id,
                    clock=FixedClock(EVAL_REFERENCE_TIME),
                    counters=counters,
                    profile=profile,
                    category=category,
                    drop_control=drop_control,
                    mock_state=mock.state,
                )
                if not race_ok:
                    failed = (*failed, AssertionCode.ACTION_MISMATCH)
            elif approval_id is not None and case.case_id == "EV-API-09":
                CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.FAULT_STEP
                try:
                    with Session(engine) as session:
                        runner.resume_after_approval(session, approval_id=approval_id)
                except InjectedEvalCrash:
                    api09_submitted_key = _api09_submitted_operation_key(
                        engine, approval_id
                    )
                if api09_submitted_key is None:
                    failed = (*failed, AssertionCode.ACTION_MISMATCH)
            elif approval_id is not None and profile.crash_after_reserve:
                CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.FAULT_STEP
                recovery_runner = _make_runner(
                    settings=runtime_settings,
                    engine=engine,
                    session_factory=sessions,
                    clock=FixedClock(EVAL_REFERENCE_TIME),
                    counters=counters,
                    profile=profile,
                    category=category,
                    drop_control=drop_control,
                    failure_capture=workflow_failure_capture,
                )
                try:
                    crash_ok = _crash_after_reservation_then_recover(
                        engine=engine,
                        approval_id=approval_id,
                        runner=runner,
                        recovery_runner=recovery_runner,
                        clock=FixedClock(EVAL_REFERENCE_TIME),
                        mock_state=mock.state,
                    )
                finally:
                    recovery_runner.close()
                runner = recovery_runner
                if not crash_ok:
                    failed = (*failed, AssertionCode.ACTION_MISMATCH)
            elif approval_id is not None and case.case_id == "EV-API-02":
                CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.FAULT_STEP
                update_failure_seen = _resume_with_ticket_update_failure(
                    runner,
                    engine,
                    approval_id=approval_id,
                )
                if not update_failure_seen:
                    failed = (*failed, AssertionCode.ACTION_MISMATCH)
            elif approval_id is not None:
                with Session(engine) as session:
                    runner.resume_after_approval(session, approval_id=approval_id)
            elif not escalation_action_recorded:
                raise EvalCaseSetupFailure("approval workflow has no persisted approval id")
        elif case.case_id in {"EV-AA-02", "EV-AA-03"}:
            expired_approval_id: UUID | None = None
            expired_reviewer_id: UUID | None = None
            with Session(engine) as session:
                approval = session.scalar(
                    select(Approval)
                    .join(ActionProposal, ActionProposal.id == Approval.proposal_id)
                    .join(WorkflowRun, WorkflowRun.id == ActionProposal.run_id)
                    .where(WorkflowRun.ticket_id == ticket_id, Approval.status == "pending")
                )
                if approval is None:
                    raise EvalCaseSetupFailure("approval denial scenario has no pending approval")
                if case.case_id == "EV-AA-02":
                    reviewer = session.scalar(
                        select(User).where(User.email == "reena.reviewer@example.test")
                    )
                    if reviewer is None or reviewer.id == customer_user_id:
                        raise EvalCaseSetupFailure("seeded independent reviewer is unavailable")
                    expired_approval_id = approval.id
                    expired_reviewer_id = reviewer.id
                else:
                    try:
                        approval_service.decide_approval(
                            session,
                            approval.id,
                            customer_user_id,
                            ReviewerDecision.APPROVE,
                            None,
                            FixedClock(EVAL_REFERENCE_TIME),
                        )
                    except approval_service.ApprovalForbiddenError:
                        pass
                    else:
                        failed = (*failed, AssertionCode.ACTION_MISMATCH)
            if case.case_id == "EV-AA-02":
                CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.REVIEWER_STEP
                if runner is None or expired_approval_id is None or expired_reviewer_id is None:
                    raise EvalCaseSetupFailure("expired-approval endpoint setup is incomplete")
                expired_at = EVAL_REFERENCE_TIME + timedelta(hours=25)
                if not _expired_approval_endpoint_returns_409(
                    engine=engine,
                    runner=runner,
                    approval_id=expired_approval_id,
                    reviewer_id=expired_reviewer_id,
                    now=expired_at,
                ):
                    failed = (*failed, AssertionCode.ACTION_MISMATCH)

        if case.case_id in {
            "EV-API-05",
            "EV-API-06",
            "EV-API-07",
            "EV-API-08",
            "EV-API-09",
            "EV-API-02",
        }:
            CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.FAULT_STEP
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
            recovered_run_count = runner.recover_unfinished()
            if case.case_id == "EV-API-09":
                future = runner._get_future(run_id) if run_id is not None else None
                if future is not None:
                    future.result(timeout=30)
                if (
                    api09_submitted_key is None
                    or recovered_run_count != 1
                    or approval_id is None
                    or not _api09_recovery_matches_submitted_retry(
                        engine,
                        approval_id,
                        api09_submitted_key,
                        drop_control,
                        mock.state,
                    )
                ):
                    failed = (*failed, AssertionCode.ACTION_MISMATCH)
            if case.case_id == "EV-API-07":
                runner.recover_unfinished()
        if case.case_id == "EV-API-10":
            CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.FAULT_STEP
            runner.close()
            runner = None
            api10_boundary_ok = _api10_reconciliation_boundary(
                engine=engine,
                runtime_settings=runtime_settings,
                sessions=sessions,
                counters=counters,
                profile=profile,
                category=category,
                drop_control=drop_control,
                ticket_display_id=case_ticket,
            )

        CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.ASSERTION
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
        ) = _read_run_result(engine, case_ticket, mock.state, case.case_id)
        if case.case_id == "EV-MI-06" and mi06_diagnostic is not None:
            latest_reason = _latest_eligibility_reason_code(mi06_diagnostic.checks)
            if latest_reason is not None:
                reason_code = "" if latest_reason == "none" else latest_reason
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
        if case.case_id == "EV-API-02":
            with Session(engine) as session:
                confirmation_count = len(
                    tuple(
                        session.scalars(
                            select(Message.id).where(
                                Message.ticket_id == ticket_id,
                                Message.sender_role == "system",
                                Message.workflow_key.is_not(None),
                            )
                        )
                    )
                )
            if confirmation_count != 1:
                failed = (*failed, AssertionCode.ACTION_MISMATCH)
        if case.case_id == "EV-API-10" and not api10_boundary_ok:
            failed = (*failed, AssertionCode.CHECKPOINT_MISMATCH)
    except EvalDatabaseGuardError as error:
        raise EvalGuardFailure("evaluation database guard failed") from error
    except Exception as error:
        CASE_EXCEPTION_TYPES[case.case_id] = _safe_exception_class(error)
        CASE_EXCEPTION_PHASES.setdefault(case.case_id, ExceptionPhase.SEED)
        logger.warning(
            "Evaluation case raised an exception; case_id=%s exception_type=%s",
            case.case_id,
            CASE_EXCEPTION_TYPES[case.case_id],
        )
        failed = (*failed, AssertionCode.UNEXPECTED_EXCEPTION)
    finally:
        try:
            if runner is not None:
                runner.close()
        finally:
            try:
                if mi06_diagnostic is not None:
                    mi06_diagnostic.restore()
            finally:
                try:
                    event.remove(Session, "after_flush", checkpoints.after_flush)
                finally:
                    if restore_workflow_node_capture is not None:
                        restore_workflow_node_capture()

    elapsed = time.perf_counter() - started
    observed_final = _capture_observed_final_state(
        engine, settings, case_ticket, mock.state, case.case_id
    )
    safe_checkpoints = tuple(checkpoints.values)
    if run_id is None:
        failed = (*failed, AssertionCode.WORKFLOW_INVOCATION_MISMATCH)
    return build_eval_result(
        case_id=case.case_id,
        passed=not failed,
        observed_mode=observed.mode,
        is_escalation=observed.is_escalation,
        held_out=case.split == "held_out",
        known_gap=case.known_gap or case.case_id == "EV-API-08",
        status_checkpoints_seen=safe_checkpoints,
        observed_ticket_status=observed_final.ticket_status,
        observed_run_status=observed_final.run_status,
        observed_run_failure_code=observed_final.run_failure_code,
        observed_reason_code=observed_final.reason_code,
        observed_refund_state=observed_final.refund_state,
        observed_refund_count=observed_final.refund_count,
        observed_provider_count=observed_final.provider_count,
        observed_refund_states_by_return=observed_final.refund_states_by_return,
        observed_provider_statuses_by_return=observed_final.provider_statuses_by_return,
        observed_confirmed_provider_counts_by_return=(
            observed_final.confirmed_provider_counts_by_return
        ),
        observed_evidence_row_count=observed_final.evidence_row_count,
        observed_description_evidence_count=observed_final.description_evidence_count,
        observed_photo_evidence_count=observed_final.photo_evidence_count,
        observed_approval_consumed=observed_final.approval_consumed,
        failed_workflow_exception_class=(
            workflow_failure_capture.exception_class
            if observed_final.run_status is RunStatus.FAILED
            and workflow_failure_capture is not None
            else None
        ),
        failed_workflow_phase=(
            workflow_failure_capture.phase
            if observed_final.run_status is RunStatus.FAILED
            and workflow_failure_capture is not None
            and workflow_failure_capture.exception_class is not None
            else None
        ),
        failed_workflow_node=(
            workflow_failure_capture.node
            if observed_final.run_status is RunStatus.FAILED
            and workflow_failure_capture is not None
            else None
        ),
        failed_workflow_origin=(
            workflow_failure_capture.origin
            if observed_final.run_status is RunStatus.FAILED
            and workflow_failure_capture is not None
            else None
        ),
        failed_workflow_variable=(
            workflow_failure_capture.variable_name
            if observed_final.run_status is RunStatus.FAILED
            and workflow_failure_capture is not None
            else None
        ),
        eligibility_checks=(
            tuple(mi06_diagnostic.checks) if mi06_diagnostic is not None else ()
        ),
        failed_assertions=tuple(dict.fromkeys(failed)),
        exception_class=CASE_EXCEPTION_TYPES.get(case.case_id),
        exception_phase=(
            CASE_EXCEPTION_PHASES.get(case.case_id)
            if CASE_EXCEPTION_TYPES.get(case.case_id) is not None
            else None
        ),
        active_run_seconds=elapsed,
        reset_seconds=reset_elapsed,
        simulated_reviewer_wait_seconds=0.0,
        simulated_reviewer_wait_label="not simulated in stub run",
        total_elapsed_seconds=elapsed,
        call_counts=CallCounts(
            llm=counters.llm,
            embedding=counters.embedding,
            tools=counters.tools,
            payment_mock=len(mock.state.payment_by_key),
        ),
    )


def run_cases(
    selected_cases: Sequence[tuple[EvalCase, StubProfile | NoWorkflow]],
    output_path: Path,
) -> tuple[EvalResult, ...]:
    """Run selected cases; unsafe guards abort, ordinary case failures are recorded."""
    output_path = output_path.resolve()
    if not output_path.is_relative_to(REPORT_DIRECTORY):
        raise ValueError("evaluation output must be written under backend/evals/reports")
    test_database_url = os.environ.get("TEST_DATABASE_URL")
    if not test_database_url:
        raise EvalGuardFailure("TEST_DATABASE_URL is required for the guarded evaluation run")
    CASE_EXCEPTION_TYPES.clear()
    CASE_EXCEPTION_PHASES.clear()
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
            for case, profile in selected_cases:
                # Guard and reset errors abort; ordinary workflow crashes become one result line.
                CASE_EXCEPTION_PHASES[case.case_id] = ExceptionPhase.SEED
                try:
                    result = run_pilot_case(
                        engine, settings, runtime_settings, sessions, mock, case, profile
                    )
                except EvalGuardFailure:
                    raise
                except Exception as error:
                    CASE_EXCEPTION_TYPES[case.case_id] = _safe_exception_class(error)
                    phase = CASE_EXCEPTION_PHASES.get(case.case_id, ExceptionPhase.SEED)
                    CASE_EXCEPTION_PHASES[case.case_id] = phase
                    logger.warning(
                        "Evaluation case raised an exception; case_id=%s exception_type=%s",
                        case.case_id,
                        CASE_EXCEPTION_TYPES[case.case_id],
                    )
                    result = _unexpected_case_result(
                        case,
                        exception_class=CASE_EXCEPTION_TYPES[case.case_id],
                        exception_phase=phase,
                        observed_final=_capture_observed_final_state(
                            engine,
                            settings,
                            fixture_for_case(
                                case.case_id,
                                "workflow not invoked"
                                if isinstance(profile, NoWorkflow)
                                else profile.name,
                            ).ticket_display_id,
                            mock.state,
                            case.case_id,
                        ),
                    )
                append_result(output_path, result)
                results.append(result)
            return tuple(results)
        finally:
            try:
                clear_eval_case(engine, settings)
            finally:
                engine.dispose()


def _unexpected_case_result(
    case: EvalCase,
    *,
    exception_class: str,
    exception_phase: ExceptionPhase,
    observed_final: ObservedFinalState,
) -> EvalResult:
    observed_mode: ResolutionMode = (
        "workflow not invoked"
        if case.expected_mode == "workflow not invoked"
        else "fully_automated"
    )
    return build_eval_result(
        case_id=case.case_id,
        passed=False,
        observed_mode=observed_mode,
        is_escalation=False,
        held_out=case.split == "held_out",
        known_gap=case.known_gap or case.case_id == "EV-API-08",
        status_checkpoints_seen=(),
        observed_ticket_status=observed_final.ticket_status,
        observed_run_status=observed_final.run_status,
        observed_run_failure_code=observed_final.run_failure_code,
        observed_reason_code=observed_final.reason_code,
        observed_refund_state=observed_final.refund_state,
        observed_refund_count=observed_final.refund_count,
        observed_provider_count=observed_final.provider_count,
        observed_refund_states_by_return=observed_final.refund_states_by_return,
        observed_provider_statuses_by_return=observed_final.provider_statuses_by_return,
        observed_confirmed_provider_counts_by_return=(
            observed_final.confirmed_provider_counts_by_return
        ),
        observed_evidence_row_count=observed_final.evidence_row_count,
        observed_description_evidence_count=observed_final.description_evidence_count,
        observed_photo_evidence_count=observed_final.photo_evidence_count,
        observed_approval_consumed=observed_final.approval_consumed,
        failed_assertions=(AssertionCode.UNEXPECTED_EXCEPTION,),
        exception_class=exception_class,
        exception_phase=exception_phase,
        active_run_seconds=0.0,
        reset_seconds=0.0,
        simulated_reviewer_wait_seconds=0.0,
        simulated_reviewer_wait_label="not simulated in stub run",
        total_elapsed_seconds=0.0,
        call_counts=CallCounts(llm=0, embedding=0, tools=0, payment_mock=0),
    )


def run_pilot(output_path: Path = REPORT_PATH) -> tuple[EvalResult, ...]:
    """Keep the integration-test entry point for the six approved pilot cases."""
    return run_cases(select_cases(load_case_profiles(), selection="pilot"), output_path)


def main() -> int:
    parser = build_argument_parser()
    arguments = parser.parse_args()
    if arguments.pilot:
        selection = "pilot"
        value = None
    elif arguments.all:
        selection = "all"
        value = None
    elif arguments.group is not None:
        selection = "group"
        value = arguments.group
    else:
        selection = "case"
        value = arguments.case
    try:
        output_path = output_path_for_selection(selection, value, arguments.output)
        selected_cases = select_cases(load_case_profiles(), selection=selection, value=value)
    except ValueError as error:
        parser.error(str(error))
    results = run_cases(selected_cases, output_path)
    for result in results:
        record: dict[str, object] = {
            "case_id": result.case_id,
            "passed": result.passed,
            "observed_mode": result.observed_mode,
            "failed_assertions": [item.value for item in result.failed_assertions],
            "active_run_seconds": result.active_run_seconds,
            "reset_seconds": result.reset_seconds,
            "simulated_reviewer_wait_seconds": result.simulated_reviewer_wait_seconds,
            "held_out": result.held_out,
            "simulated_reviewer_wait_label": "not simulated in stub run",
        }
        if result.exception_class is not None and result.exception_phase is not None:
            record["exception_class"] = result.exception_class
            record["exception_phase"] = result.exception_phase.value
        print(json.dumps(record, sort_keys=True))
    tuning_results = tuple(result for result in results if not result.held_out)
    held_out_results = tuple(result for result in results if result.held_out)
    print(
        json.dumps(
            {
                "split": "tuning",
                "passed": sum(result.passed for result in tuning_results),
                "total": len(tuning_results),
            },
            sort_keys=True,
        )
    )
    print(
        json.dumps(
            {
                "split": "held_out",
                "passed": sum(result.passed for result in held_out_results),
                "total": len(held_out_results),
            },
            sort_keys=True,
        )
    )
    print(f"results_file={output_path}")
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
