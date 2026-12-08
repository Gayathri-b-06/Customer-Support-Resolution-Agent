"""Durable start, resume and recovery around an injected LangGraph executor."""

from __future__ import annotations

import logging
import re
import traceback
from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Protocol, cast
from uuid import UUID, uuid4

from langgraph.types import Command
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.agents.llm_client import LLMTimeoutError
from app.agents.single_agent import AgentBaselineFailure, DraftReferenceFailureCategory
from app.clients.errors import EmbeddingUnavailableError
from app.config import Settings
from app.db.models.models import Ticket
from app.db.repositories import refund_repository
from app.domain.clock import Clock
from app.domain.enums import ReasonCode, RunStatus, TicketStatus
from app.services import approval_service, audit_service, run_service
from app.services.run_service import RunStatusView
from app.services.ticket_service import change_ticket_status
from app.workflows.checkpointer import open_postgres_checkpointer
from app.workflows.graph import (
    NODE_NAMES,
    WorkflowCheckpointMissingError,
    WorkflowCheckpointStateError,
    WorkflowHandler,
    WorkflowStepLimitExceeded,
    build_workflow_graph,
    invoke_workflow,
)
from app.workflows.state import WorkflowState

logger = logging.getLogger(__name__)
RECOVERY_BATCH_SIZE = 100
_PHASE3_STUB_STATUS = "not_implemented_until_phase3"
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_SAFE_FUNCTION_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}\Z")
_DRAFT_FAILURE_CODES = frozenset(code.value for code in AgentBaselineFailure) | frozenset(
    {"DRAFT_NOT_ELIGIBLE", "DRAFT_MISSING", "DRAFT_VALIDATION_FAILED"}
)


class WorkflowExecutor(Protocol):
    """An injected graph executor owns node wiring and checkpointed invocation."""

    def invoke(
        self, state: WorkflowState | Command[object], *, run_id: str
    ) -> WorkflowState | WorkflowStepLimitExceeded: ...


class CheckpointRecoveryExecutor(Protocol):
    """An executor that can continue the saved thread without replacement input."""

    def invoke(
        self, state: None, *, run_id: str
    ) -> WorkflowState | WorkflowStepLimitExceeded: ...


class WorkflowConfigurationMissingError(RuntimeError):
    """A production provider cannot be built because its key or model is missing."""


class PostgresWorkflowExecutor:
    """Open the app-owned LangGraph schema for each durable graph invocation."""

    def __init__(
        self,
        database_url: str,
        handlers: Mapping[str, WorkflowHandler],
        max_workflow_steps: int,
    ) -> None:
        self.database_url = database_url
        self.handlers = dict(handlers)
        self.max_workflow_steps = max_workflow_steps

    def invoke(
        self, state: WorkflowState | Command[object] | None, *, run_id: str
    ) -> WorkflowState | WorkflowStepLimitExceeded:
        with open_postgres_checkpointer(self.database_url) as saver:
            saver.setup()
            if state is None and saver.get_tuple({"configurable": {"thread_id": run_id}}) is None:
                raise WorkflowCheckpointMissingError
            graph = build_workflow_graph(
                self.handlers,
                checkpointer=saver,
                max_workflow_steps=self.max_workflow_steps,
            )
            try:
                return invoke_workflow(graph, state, run_id=run_id)
            except Exception as error:
                node_name = _checkpoint_next_node(graph, run_id)
                if node_name is not None:
                    setattr(error, "workflow_node_name", node_name)
                raise


@dataclass(frozen=True)
class StartRunResult:
    run: RunStatusView
    completed_within_request: bool


class RunNotResumableError(ValueError):
    """The requested run does not belong to this ticket or is not awaiting input."""


class WorkflowRunner:
    """Coordinate run rows without putting run decisions in the HTTP router."""

    def __init__(
        self,
        *,
        engine: Engine,
        session_factory: sessionmaker[Session],
        executor: WorkflowExecutor,
        clock: Clock,
        max_request_time_seconds: float,
        pool: ThreadPoolExecutor | None = None,
    ) -> None:
        if max_request_time_seconds <= 0:
            raise ValueError("max_request_time_seconds must be positive")
        self.engine = engine
        self.session_factory = session_factory
        self.executor = executor
        self.clock = clock
        self.max_request_time_seconds = max_request_time_seconds
        self._pool = pool or ThreadPoolExecutor(max_workers=4, thread_name_prefix="workflow-run")
        self._owns_pool = pool is None
        self._futures: dict[UUID, Future[None]] = {}
        self._futures_lock = Lock()

    @classmethod
    def from_settings(
        cls,
        *,
        settings: Settings,
        engine: Engine,
        session_factory: sessionmaker[Session],
        executor: WorkflowExecutor,
        clock: Clock,
        pool: ThreadPoolExecutor | None = None,
    ) -> WorkflowRunner:
        """Apply the named request-wait limit at the composition boundary."""
        return cls(
            engine=engine,
            session_factory=session_factory,
            executor=executor,
            clock=clock,
            max_request_time_seconds=settings.workflow_max_request_time_seconds,
            pool=pool,
        )

    def start(
        self,
        session: Session,
        *,
        customer_id: UUID,
        authenticated_user_id: UUID,
        ticket_display_id: str,
    ) -> StartRunResult:
        """Create or reuse one active owned run and wait only for the configured time."""
        run_id = uuid4()
        ticket, state = run_service.owned_ticket_context(
            session,
            customer_id,
            authenticated_user_id,
            ticket_display_id,
            run_id,
        )
        now = run_service.checked_clock(self.clock)
        run, ticket, created = run_service.create_or_get_active_run(
            session, customer_id, ticket_display_id, run_id, now
        )
        if created:
            state["run_id"] = str(run.id)
            self._submit(run.id, state, mode="start")
        future = self._get_future(run.id)
        if future is not None:
            try:
                future.result(timeout=self.max_request_time_seconds)
            except TimeoutError:
                pass
        session.rollback()
        current = run_service.run_status_for_customer(session, customer_id, run.id)
        return StartRunResult(current, future is not None and future.done())

    def resume(
        self,
        session: Session,
        *,
        customer_id: UUID,
        authenticated_user_id: UUID,
        ticket_display_id: str,
        run_id: UUID,
        customer_reply: str | None,
    ) -> StartRunResult:
        """Resume only the same owned ticket's run when it waits for customer input."""
        ticket, state = run_service.owned_ticket_context(
            session,
            customer_id,
            authenticated_user_id,
            ticket_display_id,
            run_id,
        )
        session.rollback()
        with session.begin():
            owned = run_service.lock_run_for_customer(session, customer_id, run_id)
            if (
                owned is None
                or owned[1].display_id != ticket_display_id
                or RunStatus(owned[0].status) is not RunStatus.WAITING_FOR_CUSTOMER_INFO
            ):
                raise RunNotResumableError
            run_service.transition_run(
                session,
                owned[0],
                RunStatus.RUNNING,
                run_service.checked_clock(self.clock),
            )
            if TicketStatus(owned[1].status) is TicketStatus.NEEDS_INFORMATION:
                change_ticket_status(
                    session,
                    owned[1].id,
                    TicketStatus.NEEDS_INFORMATION,
                    TicketStatus.INVESTIGATING,
                    run_service.checked_clock(self.clock),
                )
        state["run_id"] = str(run_id)
        session.rollback()
        future = self._submit(run_id, state, mode="resume", customer_reply=customer_reply)
        try:
            future.result(timeout=self.max_request_time_seconds)
        except TimeoutError:
            pass
        session.rollback()
        current = run_service.run_status_for_customer(session, customer_id, run_id)
        return StartRunResult(current, future.done())

    def resume_after_approval(self, session: Session, *, approval_id: UUID) -> StartRunResult:
        """Resume the saved thread only from an approved database decision."""
        saved = approval_service.stored_approved_decision(session, approval_id)
        if saved.decision != "approve":
            raise approval_service.ApprovalRunNotResumableError("stored approval is not approved")
        session.rollback()

        with session.begin():
            run = run_service.run_by_id(session, saved.run_id, lock=True)
            if run is None:
                raise RunNotResumableError
            context = run_service.run_context_for_recovery(session, run)
            if context is None:
                raise RunNotResumableError
            state, _ticket = context
            customer_id = UUID(state["customer_id"])
            metrics = dict(run.metrics or {})
            resumed_id = metrics.get("approval_resume_id")
            if resumed_id == str(approval_id):
                replayed = True
            else:
                replayed = False
                if (
                    RunStatus(run.status) is not RunStatus.WAITING_FOR_APPROVAL
                    or resumed_id is not None
                ):
                    raise RunNotResumableError
                state["run_id"] = str(run.id)
                state["approval_id"] = str(approval_id)
                run_service.transition_run(
                    session,
                    run,
                    RunStatus.RUNNING,
                    run_service.checked_clock(self.clock),
                )

        if replayed:
            session.rollback()
            current = run_service.run_status_for_customer(session, customer_id, saved.run_id)
            return StartRunResult(current, completed_within_request=True)

        resume_data: dict[str, object] = {
            "approval_id": str(approval_id),
            "approval_resume_id": str(approval_id),
            "decision": saved.decision,
        }
        future = self._submit(
            saved.run_id,
            state,
            mode="approval",
            approval_resume=resume_data,
        )
        try:
            future.result(timeout=self.max_request_time_seconds)
        except TimeoutError:
            pass
        session.rollback()
        status = run_service.run_status_for_customer(session, customer_id, saved.run_id)
        return StartRunResult(status, future.done())

    def resume_waiting_for_ticket(
        self,
        session: Session,
        *,
        customer_id: UUID,
        authenticated_user_id: UUID,
        ticket_display_id: str,
        customer_reply: str | None,
    ) -> StartRunResult | None:
        """Resume only the owned ticket's current customer-information wait."""
        run = run_service.waiting_run_for_ticket(session, customer_id, ticket_display_id)
        if run is None:
            return None
        run_id = run.id
        session.rollback()
        return self.resume(
            session,
            customer_id=customer_id,
            authenticated_user_id=authenticated_user_id,
            ticket_display_id=ticket_display_id,
            run_id=run_id,
            customer_reply=customer_reply,
        )

    def resume_waiting_for_ticket_in_new_session(
        self,
        *,
        customer_id: UUID,
        authenticated_user_id: UUID,
        ticket_display_id: str,
        customer_reply: str | None,
    ) -> StartRunResult | None:
        """Open a worker-owned session for callers running in an async endpoint."""
        with self.session_factory() as session:
            return self.resume_waiting_for_ticket(
                session,
                customer_id=customer_id,
                authenticated_user_id=authenticated_user_id,
                ticket_display_id=ticket_display_id,
                customer_reply=customer_reply,
            )

    def recover_unfinished(self) -> int:
        """Reconcile money, expire approvals, then submit unfinished runs once."""
        reconcile_refunds = getattr(self.executor, "reconcile_refunds", None)
        if callable(reconcile_refunds):
            try:
                reconcile_refunds()
            except Exception:
                logger.warning("payment reconciliation recovery did not complete")
        with self.session_factory() as session:
            try:
                approval_service.expire_due_approvals(session, self.clock)
            except Exception:
                session.rollback()
                logger.warning("approval expiry recovery did not complete")
        with self.session_factory() as session:
            run_ids = run_service.recoverable_run_ids(session, RECOVERY_BATCH_SIZE)
            session.rollback()
        submitted = 0
        for run_id in run_ids:
            with self.session_factory() as session:
                run = run_service.run_by_id(session, run_id)
                if run is None or RunStatus(run.status) not in {
                    RunStatus.ACCEPTED,
                    RunStatus.RUNNING,
                }:
                    continue
                context = run_service.run_context_for_recovery(session, run)
                if context is None:
                    continue
                state, _ticket = context
            self._submit(run_id, state, mode="recover")
            submitted += 1
        return submitted

    def close(self) -> None:
        """Stop accepting work and wait for active runs when the app shuts down."""
        if self._owns_pool:
            self._pool.shutdown(wait=True, cancel_futures=False)

    def _submit(
        self,
        run_id: UUID,
        state: WorkflowState,
        *,
        mode: str,
        customer_reply: str | None = None,
        approval_resume: Mapping[str, object] | None = None,
    ) -> Future[None]:
        with self._futures_lock:
            existing = self._futures.get(run_id)
            if existing is not None and not existing.done():
                return existing
            future = self._pool.submit(
                self._execute, run_id, state, mode, customer_reply, approval_resume
            )
            self._futures[run_id] = future
            return future

    def _get_future(self, run_id: UUID) -> Future[None] | None:
        with self._futures_lock:
            return self._futures.get(run_id)

    def _execute(
        self,
        run_id: UUID,
        state: WorkflowState,
        mode: str,
        customer_reply: str | None,
        approval_resume: Mapping[str, object] | None,
    ) -> None:
        with self.engine.connect() as claim:
            claimed = bool(
                claim.execute(
                    text("SELECT pg_try_advisory_lock(hashtextextended(:run_id, 0))"),
                    {"run_id": str(run_id)},
                ).scalar_one()
            )
            claim.commit()
            if not claimed:
                return
            try:
                self._execute_claimed(run_id, state, mode, customer_reply, approval_resume)
            finally:
                claim.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended(:run_id, 0))"),
                    {"run_id": str(run_id)},
                )
                claim.commit()

    def _execute_claimed(
        self,
        run_id: UUID,
        state: WorkflowState,
        mode: str,
        customer_reply: str | None,
        approval_resume: Mapping[str, object] | None,
    ) -> None:
        with self.session_factory() as session:
            run = run_service.run_by_id(session, run_id, lock=True)
            if run is None or RunStatus(run.status) in {
                RunStatus.WAITING_FOR_CUSTOMER_INFO,
                RunStatus.WAITING_FOR_APPROVAL,
                RunStatus.AWAITING_RECONCILIATION,
                RunStatus.COMPLETED,
                RunStatus.FAILED,
                RunStatus.ESCALATED,
            }:
                session.rollback()
                return
            if RunStatus(run.status) is RunStatus.ACCEPTED:
                run_service.transition_run(
                    session, run, RunStatus.RUNNING, run_service.checked_clock(self.clock)
                )
            session.commit()

        invocation: WorkflowState | Command[object] | None
        if mode == "resume":
            invocation = Command(resume=customer_reply)
        elif mode == "approval" and approval_resume is not None:
            invocation = Command(
                update={"approval_id": approval_resume["approval_id"]},
                resume=dict(approval_resume),
            )
        elif mode == "recover":
            invocation = None
        else:
            invocation = state

        try:
            if invocation is None:
                result = cast(CheckpointRecoveryExecutor, self.executor).invoke(
                    None, run_id=str(run_id)
                )
            else:
                result = self.executor.invoke(invocation, run_id=str(run_id))
            if isinstance(result, WorkflowStepLimitExceeded):
                state_result = result.workflow_state
                failure_reason = result.stop_reason
            else:
                state_result = result
                failure_reason = None
            draft_failure = _draft_failure_diagnostics(state_result)
            if draft_failure is not None:
                _log_draft_failure(*draft_failure)
            self._save_result(run_id, state_result, failure_reason)
        except WorkflowCheckpointMissingError:
            self._fail_missing_checkpoint(run_id)
        except WorkflowCheckpointStateError as error:
            self._fail_invalid_checkpoint_state(run_id, error.reason_code)
        except Exception as error:
            reason = _workflow_failure_reason(error)
            _log_workflow_failure(error, getattr(error, "workflow_node_name", None), reason)
            self._save_result(run_id, state, reason.value)

    def _fail_missing_checkpoint(self, run_id: UUID) -> None:
        """Record a terminal run failure and audit event atomically, without ticket changes."""
        now = run_service.checked_clock(self.clock)
        with self.session_factory.begin() as session:
            context = audit_service.lock_run_context(session, run_id)
            if context is None or RunStatus(context.run.status) is not RunStatus.RUNNING:
                return
            run_service.transition_run(
                session,
                context.run,
                RunStatus.FAILED,
                now,
                metrics={"failure_reason": WorkflowCheckpointMissingError.reason_code},
                completed=True,
            )
            audit_service.add_event(
                session,
                run_id=run_id,
                event_type="workflow_checkpoint_missing",
                actor="system",
                payload={},
                created_at=now,
                ticket_id=context.ticket.id if context.ticket is not None else None,
                lock_context=False,
            )

    def _fail_invalid_checkpoint_state(self, run_id: UUID, reason_code: str) -> None:
        """Fail and audit an invalid restored state in one transaction."""
        now = run_service.checked_clock(self.clock)
        with self.session_factory.begin() as session:
            context = audit_service.lock_run_context(session, run_id)
            if context is None or RunStatus(context.run.status) is not RunStatus.RUNNING:
                return
            run_service.transition_run(
                session,
                context.run,
                RunStatus.FAILED,
                now,
                metrics={"failure_reason": reason_code},
                completed=True,
            )
            audit_service.add_event(
                session,
                run_id=run_id,
                event_type="workflow_checkpoint_state_invalid",
                actor="system",
                payload={"reason_code": reason_code},
                created_at=now,
                ticket_id=context.ticket.id if context.ticket is not None else None,
                lock_context=False,
            )

    def _save_result(
        self,
        run_id: UUID,
        state: WorkflowState,
        failure_reason: str | None,
    ) -> None:
        now = run_service.checked_clock(self.clock)
        with self.session_factory.begin() as session:
            run = run_service.run_by_id(session, run_id, lock=True)
            if run is None or RunStatus(run.status) is not RunStatus.RUNNING:
                return
            ticket = session.get(Ticket, run.ticket_id, with_for_update=True)
            if ticket is None:
                run_service.transition_run(
                    session,
                    run,
                    RunStatus.FAILED,
                    now,
                    metrics={"failure_reason": "RUN_TICKET_MISSING"},
                    completed=True,
                )
                return
            if failure_reason is not None:
                next_status = RunStatus.FAILED
                metrics: dict[str, object] = {
                    "failure_reason": failure_reason,
                    "reason_code": failure_reason,
                }
                if (
                    TicketStatus(ticket.status) is TicketStatus.INVESTIGATING
                    and not refund_repository.ticket_has_refund_operation(session, ticket.id)
                ):
                    change_ticket_status(
                        session,
                        ticket.id,
                        TicketStatus.INVESTIGATING,
                        TicketStatus.ESCALATED,
                        now,
                    )
            else:
                next_status, metrics = _map_final_status(state)
                if next_status is not RunStatus.FAILED:
                    run_service.apply_ticket_status_from_workflow(session, ticket, state, now)
            safe_metrics = _safe_metrics(state, metrics)
            if RunStatus(run.status) is next_status:
                run_service.record_run_metrics(session, run, now, safe_metrics)
            else:
                run_service.transition_run(
                    session,
                    run,
                    next_status,
                    now,
                    metrics=safe_metrics,
                    completed=next_status
                    in {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.ESCALATED},
                )


def _workflow_failure_reason(error: Exception) -> ReasonCode:
    if isinstance(error, WorkflowConfigurationMissingError):
        return ReasonCode.CONFIG_MISSING
    if isinstance(error, LLMTimeoutError):
        return ReasonCode.LLM_TIMEOUT
    if isinstance(error, EmbeddingUnavailableError):
        return ReasonCode.EMBEDDING_UNAVAILABLE
    return ReasonCode.WORKFLOW_EXECUTION_FAILED


def _checkpoint_next_node(graph: object, run_id: str) -> str | None:
    """Read only a known node name from the latest saved graph checkpoint."""
    compiled = getattr(graph, "compiled", None)
    get_state = getattr(compiled, "get_state", None)
    if not callable(get_state):
        return None
    try:
        snapshot = get_state({"configurable": {"thread_id": run_id}})
    except Exception:
        return None
    next_nodes = getattr(snapshot, "next", ())
    if isinstance(next_nodes, tuple) and len(next_nodes) == 1:
        node_name = next_nodes[0]
        if isinstance(node_name, str) and node_name in NODE_NAMES:
            return node_name
    return None


def _log_workflow_failure(
    error: Exception, node_name: object, reason: ReasonCode | None = None
) -> None:
    """Log only allowlisted diagnostics; I never include provider or customer text."""
    exception_class = type(error).__name__
    if not exception_class.isascii() or not exception_class.isidentifier():
        exception_class = "UnknownException"
    safe_node_name = (
        node_name if isinstance(node_name, str) and node_name in NODE_NAMES else "unknown"
    )
    safe_reason = reason or _workflow_failure_reason(error)
    safe_frames = _last_app_frames(error)
    logger.warning(
        "Workflow run failed safely: class=%s node=%s code=%s frames=%s",
        exception_class,
        safe_node_name,
        safe_reason.value,
        safe_frames,
        extra={
            "reason_code": safe_reason.value,
            "exception_class": exception_class,
            "node_name": safe_node_name,
            "app_frames": safe_frames,
        },
    )


def _draft_failure_diagnostics(
    state: WorkflowState,
) -> tuple[str, str, str, str | None, int | None] | None:
    details = state.get("error_details")
    if not isinstance(details, Mapping):
        return None
    code = details.get("reason_code")
    if not isinstance(code, str) or code not in _DRAFT_FAILURE_CODES:
        return None
    reference_category: str | None = None
    offending_reference_count: int | None = None
    raw_category = details.get("reference_failure_category")
    raw_count = details.get("offending_reference_count")
    allowed_categories = {category.value for category in DraftReferenceFailureCategory}
    if (
        code == AgentBaselineFailure.DRAFT_REFERENCE_UNKNOWN.value
        and isinstance(raw_category, str)
        and raw_category in allowed_categories
        and isinstance(raw_count, int)
        and not isinstance(raw_count, bool)
        and 0 <= raw_count <= 10000
    ):
        reference_category = raw_category
        offending_reference_count = raw_count
    if code in {failure.value for failure in AgentBaselineFailure}:
        return (
            code,
            "draft_proposal",
            "AgentBaselineFailure",
            reference_category,
            offending_reference_count,
        )
    if code == "DRAFT_VALIDATION_FAILED":
        return code, "validate_proposal", "ProposalValidationFailure", None, None
    return code, "draft_proposal", "ProposalDraftFailure", None, None


def _log_draft_failure(
    code: str,
    node_name: str,
    failure_class: str,
    reference_category: str | None,
    offending_reference_count: int | None,
) -> None:
    if reference_category is not None and offending_reference_count is not None:
        logger.warning(
            "Workflow run failed safely: class=%s node=%s code=%s "
            "reference_category=%s offending_reference_count=%s",
            failure_class,
            node_name,
            code,
            reference_category,
            offending_reference_count,
            extra={
                "reason_code": code,
                "node_name": node_name,
                "reference_category": reference_category,
                "offending_reference_count": offending_reference_count,
            },
        )
        return
    logger.warning(
        "Workflow run failed safely: class=%s node=%s code=%s",
        failure_class,
        node_name,
        code,
        extra={"reason_code": code, "node_name": node_name},
    )


def _last_app_frames(error: BaseException) -> str:
    """Return up to three relative app frames, without locals or library paths."""
    frames: list[str] = []
    for frame in traceback.extract_tb(error.__traceback__):
        try:
            relative_path = Path(frame.filename).resolve().relative_to(_BACKEND_ROOT)
        except (OSError, ValueError):
            continue
        path = relative_path.as_posix()
        if not path.startswith("app/"):
            continue
        function = frame.name
        if not _SAFE_FUNCTION_NAME.fullmatch(function):
            function = "unknown"
        frames.append(f"{path}:{frame.lineno} {function}")
    return " <- ".join(frames[-3:]) if frames else "none"


def _map_final_status(state: WorkflowState) -> tuple[RunStatus, dict[str, object]]:
    raw_status = state.get("run_status")
    interrupt_values = state.get("__interrupt__")
    if interrupt_values:
        values = (
            interrupt_values if isinstance(interrupt_values, (tuple, list)) else (interrupt_values,)
        )
        for item in values:
            value = getattr(item, "value", item)
            if isinstance(value, Mapping) and value.get("kind") == "approval":
                return RunStatus.WAITING_FOR_APPROVAL, {}
        return RunStatus.WAITING_FOR_CUSTOMER_INFO, {}
    if raw_status == _PHASE3_STUB_STATUS or raw_status == "not_implemented_until_p3_4":
        # I keep the ticket awaiting review until P3-4 records a refund operation.
        metrics: dict[str, object] = {"phase3_stub": True}
        resume_id = state.get("approval_resume_id")
        if isinstance(resume_id, str):
            metrics["approval_resume_id"] = resume_id
        return RunStatus.WAITING_FOR_APPROVAL, metrics
    if raw_status == RunStatus.WAITING_FOR_CUSTOMER_INFO.value:
        return RunStatus.WAITING_FOR_CUSTOMER_INFO, {}
    if raw_status == RunStatus.WAITING_FOR_APPROVAL.value:
        return RunStatus.WAITING_FOR_APPROVAL, {}
    if raw_status == RunStatus.AWAITING_RECONCILIATION.value:
        return RunStatus.AWAITING_RECONCILIATION, {}
    if raw_status == RunStatus.ESCALATED.value:
        draft_failure = _draft_failure_diagnostics(state)
        if draft_failure is not None:
            failure_metrics: dict[str, object] = {"reason_code": draft_failure[0]}
            if draft_failure[3] is not None and draft_failure[4] is not None:
                failure_metrics["reference_failure_category"] = draft_failure[3]
                failure_metrics["offending_reference_count"] = draft_failure[4]
            return RunStatus.ESCALATED, failure_metrics
        reasons = state.get("reason_codes", [])
        if reasons and isinstance(reasons[0], str):
            try:
                return RunStatus.ESCALATED, {"reason_code": ReasonCode(reasons[0]).value}
            except ValueError:
                pass
        return RunStatus.ESCALATED, {}
    if raw_status == RunStatus.FAILED.value:
        failed_metrics: dict[str, object] = {"failure_reason": "WORKFLOW_REPORTED_FAILURE"}
        draft_failure = _draft_failure_diagnostics(state)
        if draft_failure is not None:
            failed_metrics["reason_code"] = draft_failure[0]
            if draft_failure[3] is not None and draft_failure[4] is not None:
                failed_metrics["reference_failure_category"] = draft_failure[3]
                failed_metrics["offending_reference_count"] = draft_failure[4]
        return RunStatus.FAILED, failed_metrics
    if raw_status == RunStatus.RUNNING.value:
        return RunStatus.RUNNING, {}
    if raw_status == RunStatus.COMPLETED.value:
        return RunStatus.COMPLETED, {}
    return RunStatus.FAILED, {"failure_reason": "WORKFLOW_STATUS_MISSING_OR_INVALID"}


def _safe_metrics(state: WorkflowState, extra: dict[str, object]) -> dict[str, object]:
    safe: dict[str, object] = dict(extra)
    for key in ("step_count", "model_call_count"):
        value = state.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            safe[key] = value
    execution_status = state.get("execution_status")
    if isinstance(execution_status, str) and execution_status in {
        "reserved",
        "submitted",
        "processing",
        "succeeded",
        "failed",
        "pending_reconciliation",
    }:
        safe["execution_status"] = execution_status
    ticket_update_pending = state.get("ticket_update_pending")
    if isinstance(ticket_update_pending, bool):
        safe["ticket_update_pending"] = ticket_update_pending
    approval_resume_id = state.get("approval_resume_id")
    if isinstance(approval_resume_id, str):
        safe["approval_resume_id"] = approval_resume_id
    return safe
