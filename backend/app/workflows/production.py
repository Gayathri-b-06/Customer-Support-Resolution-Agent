"""Production node wiring for durable, code-verified ticket workflows."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from datetime import date
from typing import Protocol, cast
from uuid import UUID

from langgraph.types import Command
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.agents.classifier import classify_complaint
from app.agents.llm_client import (
    LLMClient,
    LLMClientLimits,
    PerRunBudget,
    TokenPacer,
    create_groq_transport,
)
from app.agents.single_agent import ReadOnlyTool, VerifiedEligibility, run_single_agent
from app.clients.embedding_client import EmbeddingClient, EmbeddingProvider
from app.clients.errors import ProviderClientError
from app.clients.models import TrackingResult
from app.clients.payment_client import PaymentClient
from app.clients.shipping_client import ShippingClient
from app.config import Settings
from app.db.models.models import Message, Order, Ticket
from app.db.repositories import (
    eligibility_repository,
    message_repository,
    order_repository,
    refund_repository,
)
from app.domain.clock import Clock, SystemClock, business_date_from_utc
from app.domain.enums import (
    ComplaintCategory,
    EligibilityOutcome,
    MessageSenderRole,
    ReasonCode,
    RunStatus,
    TicketStatus,
)
from app.domain.status_messages import (
    CUSTOMER_INFORMATION_REQUEST_DETAIL,
    eligibility_status_detail,
    order_status_answer_message,
)
from app.policies.retrieval import retrieve_policy
from app.services import (
    audit_service,
    eligibility_loader,
    evidence_service,
    message_service,
    proposal_service,
    refund_service,
    ticket_service,
)
from app.services.agent_tool_service import AgentToolServices
from app.services.chat_card_service import (
    SHIPPING_LIMITATION,
    build_order_card,
    build_refund_proposal_card,
    build_status_card,
    build_upload_request_card,
)
from app.services.eligibility import EligibilityResult, evaluate_eligibility
from app.services.eligibility_loader import LoadedEligibilityInput
from app.services.ownership import order_for_customer_context, ticket_for_customer_context
from app.services.policy_params import parse_rule_params, select_primary_policy
from app.tools.registry import build_agent_tools
from app.tools.results import OrderData, OrderItemData
from app.workflows.checkpointer import open_postgres_checkpointer
from app.workflows.graph import (
    WorkflowCheckpointMissingError,
    WorkflowCheckpointStateError,
    WorkflowHandler,
    WorkflowStepLimitExceeded,
    build_workflow_graph,
    invoke_workflow,
)
from app.workflows.nodes.classify import record_classification
from app.workflows.nodes.wait_for_approval import wait_for_approval
from app.workflows.nodes.wait_for_customer import wait_for_customer
from app.workflows.routing import apply_policy_retrieval_gate
from app.workflows.runner import WorkflowConfigurationMissingError, WorkflowRunner
from app.workflows.state import WorkflowState


class ClosableEmbeddingProvider(EmbeddingProvider, Protocol):
    def close(self) -> None: ...


class WorkflowShippingClient(Protocol):
    def get_tracking(self, display_id: str) -> TrackingResult: ...

    def close(self) -> None: ...


class AuditedReadTool:
    """Record only the allowlisted tool name and success bit, never its output."""

    def __init__(
        self,
        tool: ReadOnlyTool,
        session_factory: sessionmaker[Session],
        clock: Clock,
        run_id: str,
    ) -> None:
        self._tool = tool
        self._session_factory = session_factory
        self._clock = clock
        self.name = tool.name
        self.description = tool.description
        self.arguments_model = tool.arguments_model
        self.read_only = tool.read_only
        self._run_id = UUID(run_id)

    def invoke(self, arguments: object) -> object:
        try:
            result = self._tool.invoke(arguments)
        except Exception:
            self._record(False)
            raise
        model_dump = getattr(result, "model_dump", None)
        serialized = model_dump() if callable(model_dump) else {}
        success = isinstance(serialized, dict) and serialized.get("success") is not False
        self._record(success)
        return result

    def _record(self, success: bool) -> None:
        with self._session_factory() as session, session.begin():
            audit_service.add_event(
                session,
                run_id=self._run_id,
                event_type="tool_completed",
                actor="workflow",
                payload={"tool": self.name, "success": success},
                created_at=self._clock.now_utc(),
            )


EmbeddingFactory = Callable[[], ClosableEmbeddingProvider]
ShippingFactory = Callable[[], WorkflowShippingClient]
LLMFactory = Callable[[PerRunBudget, TokenPacer], LLMClient]
PaymentFactory = Callable[[], PaymentClient]
logger = logging.getLogger(__name__)


class ProductionWorkflowExecutor:
    """Create per-invocation clients and bind all production workflow handlers."""

    def __init__(
        self,
        *,
        database_url: str,
        session_factory: sessionmaker[Session],
        clock: Clock,
        settings: Settings,
        llm_factory: LLMFactory,
        embedding_factory: EmbeddingFactory,
        shipping_factory: ShippingFactory,
        payment_factory: PaymentFactory,
        token_pacer: TokenPacer,
    ) -> None:
        self.database_url = database_url
        self.session_factory = session_factory
        self.clock = clock
        self.settings = settings
        self.llm_factory = llm_factory
        self.embedding_factory = embedding_factory
        self.shipping_factory = shipping_factory
        self.payment_factory = payment_factory
        self.token_pacer = token_pacer

    def invoke(
        self, state: WorkflowState | Command[object] | None, *, run_id: str
    ) -> WorkflowState | WorkflowStepLimitExceeded:
        budget = PerRunBudget(self.settings.max_model_calls_per_run)
        stack = ExitStack()
        try:
            llm = self.llm_factory(budget, self.token_pacer)
            stack.callback(llm.close)
            embedding = self.embedding_factory()
            stack.callback(embedding.close)
            shipping = self.shipping_factory()
            stack.callback(shipping.close)
            payment = self.payment_factory()
            stack.callback(payment.close)
            with open_postgres_checkpointer(self.database_url) as saver:
                saver.setup()
                if state is None or isinstance(state, Command):
                    checkpoint = saver.get_tuple({"configurable": {"thread_id": run_id}})
                    if checkpoint is None:
                        raise WorkflowCheckpointMissingError
                    values = checkpoint.checkpoint.get("channel_values", {})
                    if not isinstance(values, Mapping):
                        raise WorkflowCheckpointStateError
                    saved_count = values.get("model_call_count", 0)
                    if isinstance(saved_count, int) and not isinstance(saved_count, bool):
                        budget.calls_used = min(saved_count, budget.max_model_calls)
                    category = _restored_complaint_category(values)
                    state = _with_restored_category(state, category)
                handlers = _build_handlers(
                    session_factory=self.session_factory,
                    clock=self.clock,
                    settings=self.settings,
                    llm=llm,
                    budget=budget,
                    embedding=embedding,
                    shipping=shipping,
                    payment=payment,
                )
                graph = build_workflow_graph(
                    handlers,
                    checkpointer=saver,
                    max_workflow_steps=self.settings.max_workflow_steps,
                )
                return invoke_workflow(graph, state, run_id=run_id)
        finally:
            stack.close()

    def reconcile_refunds(self) -> int:
        """Reconcile first, then retry saved-success ticket updates once per pass."""
        reconciled = 0
        try:
            with self.payment_factory() as payment:
                with self.session_factory() as session:
                    operation_ids = refund_repository.recoverable_ids(session, 100)
                    session.rollback()
                for operation_id in operation_ids:
                    with self.session_factory() as session:
                        try:
                            refund_service.reconcile_refund_operation(
                                session, operation_id, payment, self.clock
                            )
                        except ProviderClientError:
                            # I keep provider outages from aborting recovery of other records.
                            session.rollback()
                            continue
                        reconciled += 1
        except ProviderClientError:
            logger.warning("payment provider unavailable during refund recovery")

        with self.session_factory() as session:
            ticket_updates = refund_service.retry_succeeded_ticket_updates(session, self.clock)
        return reconciled + ticket_updates


def _with_restored_category(
    invocation: WorkflowState | Command[object] | None,
    category: ComplaintCategory,
) -> WorkflowState | Command[object]:
    """Apply the validated category at the production checkpoint-resume boundary."""
    if isinstance(invocation, Command):
        updates = dict(invocation.update) if isinstance(invocation.update, Mapping) else {}
        updates["complaint_category"] = category
        return Command(
            graph=invocation.graph,
            update=updates,
            resume=invocation.resume,
            goto=invocation.goto,
        )
    if invocation is None:
        return Command(update={"complaint_category": category})
    return invocation


def _restored_complaint_category(
    checkpoint_values: Mapping[str, object],
) -> ComplaintCategory:
    """Validate the enum value read from a saved checkpoint without logging its contents."""
    value = checkpoint_values.get("complaint_category")
    if isinstance(value, ComplaintCategory):
        return value
    if not isinstance(value, str):
        raise WorkflowCheckpointStateError
    try:
        return ComplaintCategory(value)
    except ValueError as error:
        raise WorkflowCheckpointStateError from error


def build_production_workflow_runner(
    *,
    settings: Settings,
    engine: Engine,
    session_factory: sessionmaker[Session],
    clock: Clock | None = None,
    llm_factory: LLMFactory | None = None,
    embedding_factory: EmbeddingFactory | None = None,
    shipping_factory: ShippingFactory | None = None,
    payment_factory: PaymentFactory | None = None,
) -> WorkflowRunner:
    """Compose clients and an executor at the app boundary; tests can inject stubs."""
    database_url = settings.database_url.get_secret_value()
    parsed = make_url(database_url)
    if parsed.drivername != "postgresql+psycopg":
        raise ValueError("The production workflow requires the configured PostgreSQL driver")

    timeout = float(settings.provider_timeout_seconds)
    limits = LLMClientLimits(
        timeout_seconds=timeout,
        max_model_calls_per_run=settings.max_model_calls_per_run,
        max_retries=settings.max_retries,
        max_output_tokens=settings.llm_max_output_tokens,
        tokens_per_minute=settings.llm_tokens_per_minute,
        max_retry_after_seconds=settings.llm_max_retry_after_seconds,
    )
    pacer = TokenPacer(settings.llm_tokens_per_minute)

    def default_llm_factory(budget: PerRunBudget, shared_pacer: TokenPacer) -> LLMClient:
        if settings.groq_api_key is None or not settings.llm_model:
            raise WorkflowConfigurationMissingError
        return LLMClient(
            settings.llm_model,
            settings.groq_api_key,
            limits,
            create_groq_transport(),
            budget,
            shared_pacer,
        )

    def default_embedding_factory() -> ClosableEmbeddingProvider:
        if settings.nvidia_api_key is None or not settings.embedding_model:
            raise WorkflowConfigurationMissingError
        return EmbeddingClient(
            settings.nvidia_api_key,
            settings.embedding_model,
            timeout,
        )

    def default_shipping_factory() -> ShippingClient:
        return ShippingClient(
            settings.shipping_service_url,
            timeout,
            settings.max_retries,
        )

    def default_payment_factory() -> PaymentClient:
        return PaymentClient(
            settings.payment_service_url,
            timeout,
            settings.max_retries,
        )

    selected_llm_factory: LLMFactory = (
        llm_factory if llm_factory is not None else default_llm_factory
    )
    selected_embedding_factory: EmbeddingFactory = (
        embedding_factory if embedding_factory is not None else default_embedding_factory
    )
    selected_shipping_factory: ShippingFactory = (
        shipping_factory if shipping_factory is not None else default_shipping_factory
    )
    selected_payment_factory = (
        payment_factory if payment_factory is not None else default_payment_factory
    )
    executor = ProductionWorkflowExecutor(
        database_url=database_url,
        session_factory=session_factory,
        clock=clock or SystemClock(),
        settings=settings,
        llm_factory=selected_llm_factory,
        embedding_factory=selected_embedding_factory,
        shipping_factory=selected_shipping_factory,
        payment_factory=selected_payment_factory,
        token_pacer=pacer,
    )
    return WorkflowRunner.from_settings(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        executor=executor,
        clock=clock or SystemClock(),
    )


def _build_handlers(
    *,
    session_factory: sessionmaker[Session],
    clock: Clock,
    settings: Settings,
    llm: LLMClient,
    budget: PerRunBudget,
    embedding: EmbeddingProvider,
    shipping: WorkflowShippingClient,
    payment: refund_service.PaymentExecutor | None = None,
) -> Mapping[str, WorkflowHandler]:
    def load_context(state: WorkflowState) -> dict[str, object]:
        with session_factory() as session:
            ticket, order = _verified_ticket_order(session, state)
            messages = message_repository.all_for_ticket(session, ticket.id)
            latest = _latest_customer_message(messages)
            return {
                "ticket_display_id": ticket.display_id,
                "customer_message": latest.body if latest is not None else "",
                "policy_date": business_date_from_utc(order.purchased_at).isoformat(),
            }

    def classify(state: WorkflowState) -> dict[str, object]:
        result = classify_complaint(
            llm,
            state.get("customer_message", ""),
            state["complaint_category"],
        )
        updates = record_classification(state, result)
        with session_factory() as session, session.begin():
            audit_service.add_event(
                session,
                run_id=UUID(state["run_id"]),
                event_type="classification_completed",
                actor="workflow",
                payload={
                    "category": result.category.value,
                    "confidence": result.confidence.value,
                    "mismatch": updates["classifier_mismatch"],
                    "mixed_issue": result.mixed_issue,
                    "prompt_version": result.prompt_version,
                },
                created_at=clock.now_utc(),
            )
        return {**updates, "model_call_count": budget.calls_used}

    def gather_facts(state: WorkflowState) -> dict[str, object]:
        with session_factory() as session:
            ticket, _order = _verified_ticket_order(session, state)
            messages = message_repository.all_for_ticket(session, ticket.id)
            latest = _latest_customer_message(messages)
            if (
                latest is not None
                and ComplaintCategory(ticket.category) is ComplaintCategory.DAMAGED_ITEM
            ):
                evidence_service.capture_damage_description_from_message(
                    session,
                    UUID(state["customer_id"]),
                    ticket.display_id,
                    latest.id,
                )
            evidence = eligibility_repository.list_ticket_evidence(session, ticket.id)
            return {
                "customer_message": latest.body if latest is not None else "",
                "verified_facts": {
                    "evidence_refs": [str(row.id) for row in evidence],
                    "description_present": any(row.kind == "description" for row in evidence),
                    "photo_count": sum(row.kind == "photo" for row in evidence),
                },
            }

    def retrieve_policy_node(state: WorkflowState) -> dict[str, object]:
        category = state["complaint_category"]
        if category is ComplaintCategory.ORDER_STATUS:
            return {"policy_references": [], "keyword_only": False}
        with session_factory() as session:
            query = state.get("customer_message", "") or category.value.replace("_", " ")
            result = retrieve_policy(
                session.connection(),
                embedding,
                category=category,
                policy_date=date.fromisoformat(state["policy_date"]),
                query=query,
            )
            return {
                "policy_references": [
                    {
                        "document": passage.document,
                        "version": passage.version,
                        "section": passage.section,
                        "content": passage.content,
                    }
                    for passage in result.passages
                ],
                "keyword_only": result.keyword_only,
            }

    def run_rules(state: WorkflowState) -> dict[str, object]:
        category = state["complaint_category"]
        if category is ComplaintCategory.ORDER_STATUS:
            with session_factory() as session, session.begin():
                audit_service.add_event(
                    session,
                    run_id=UUID(state["run_id"]),
                    event_type="rules_completed",
                    actor="workflow",
                    payload={"outcome": EligibilityOutcome.ELIGIBLE.value},
                    created_at=clock.now_utc(),
                )
            return {"eligibility_outcome": EligibilityOutcome.ELIGIBLE, "reason_codes": []}
        with session_factory() as session, session.begin():
            loaded = eligibility_loader.load_eligibility_input(
                session, state["ticket_display_id"], UUID(state["customer_id"])
            )
            if isinstance(loaded, EligibilityResult):
                result = loaded
            else:
                result = evaluate_eligibility(loaded.facts, loaded.policies, now=clock.now_utc())
            outcome, retrieval_reason = apply_policy_retrieval_gate(
                result.outcome, state.get("policy_references", [])
            )
            refs = state.get("verified_facts", {}).get("evidence_refs", [])
            audit_service.add_event(
                session,
                run_id=UUID(state["run_id"]),
                event_type="rules_completed",
                actor="workflow",
                payload={
                    "outcome": outcome.value,
                    "reason_code": retrieval_reason.value
                    if retrieval_reason is not None
                    else result.reason.value if result.reason is not None else None,
                },
                created_at=clock.now_utc(),
            )
            return {
                "eligibility_outcome": outcome,
                "reason_codes": (
                    [retrieval_reason.value]
                    if retrieval_reason
                    else ([result.reason.value] if result.reason else [])
                ),
                **(
                    {"computed_amount_paise": result.amount_paise}
                    if result.amount_paise is not None and outcome is result.outcome
                    else {}
                ),
                "evidence_references": list(refs) if isinstance(refs, list) else [],
            }

    def ask_customer(state: WorkflowState) -> dict[str, object]:
        outcome = state.get("eligibility_outcome")
        reasons = state.get("reason_codes", [])
        reason = reasons[0] if reasons else ""
        with session_factory() as session:
            ticket, _order = _verified_ticket_order(session, state)
            ticket_id = ticket.id
            category = ComplaintCategory(ticket.category)
            if (
                category is ComplaintCategory.DAMAGED_ITEM
                and reason == ReasonCode.EVIDENCE_MISSING.value
            ):
                loaded = eligibility_loader.load_eligibility_input(
                    session, ticket.display_id, UUID(state["customer_id"])
                )
                if isinstance(loaded, LoadedEligibilityInput):
                    selection = select_primary_policy(
                        category, loaded.facts.purchase_at, loaded.policies
                    )
                    if selection.policy is not None:
                        parameters = parse_rule_params(selection.policy.rule_params)
                        photo_count_value = state.get("verified_facts", {}).get("photo_count", 0)
                        photo_count = (
                            photo_count_value
                            if isinstance(photo_count_value, int)
                            and not isinstance(photo_count_value, bool)
                            else 0
                        )
                        if photo_count == 0:
                            card = build_upload_request_card(
                                parameters.evidence_max_bytes,
                                parameters.evidence_allowed_types,
                            )
                            message_service.add_agent_card_message(
                                session,
                                ticket_id,
                                card,
                                f"{state['run_id']}:upload-request:{photo_count}",
                                clock,
                            )
            question = CUSTOMER_INFORMATION_REQUEST_DETAIL
            card = build_status_card(
                TicketStatus.NEEDS_INFORMATION,
                detail=CUSTOMER_INFORMATION_REQUEST_DETAIL,
            )
            message_service.add_agent_card_message(
                session, ticket_id, card, f"{state['run_id']}:needs-information", clock
            )
            return {
                "pending_question": question,
                "run_status": "waiting_for_customer_info",
                "eligibility_outcome": outcome,
            }

    def answer_only(state: WorkflowState) -> dict[str, object]:
        run_status = "completed"
        with session_factory() as session:
            ticket, order = _verified_ticket_order(session, state)
            if ticket.category == ComplaintCategory.ORDER_STATUS.value:
                order_data, tracking = _order_data(session, order, shipping)
                resolved = tracking is not None
                status = TicketStatus.RESOLVED if resolved else TicketStatus.ESCALATED
                if not resolved:
                    run_status = "escalated"
                detail = (
                    order_status_answer_message(order_data.order_status, tracking.status)
                    if tracking is not None
                    else None
                )
                card = build_order_card(
                    order_data,
                    ticket_status=status,
                    status_detail=detail,
                    tracking=tracking,
                )
                message_service.add_agent_card_message(
                    session, ticket.id, card, f"{state['run_id']}:order-status", clock
                )
                with session.begin():
                    ticket_service.change_ticket_status(
                        session,
                        ticket.id,
                        TicketStatus.INVESTIGATING,
                        status,
                        clock.now_utc(),
                        verified_answer_delivered=resolved,
                    )
            else:
                status = _status_for_outcome(state.get("eligibility_outcome"))
                reasons = state.get("reason_codes", [])
                reason = ReasonCode(reasons[0]) if isinstance(reasons, list) and reasons else None
                detail = eligibility_status_detail(reason)
                card = build_status_card(status, detail=detail)
                message_service.add_agent_card_message(
                    session, ticket.id, card, f"{state['run_id']}:eligibility-result", clock
                )
        return {"run_status": run_status}

    def escalate(state: WorkflowState) -> dict[str, object]:
        with session_factory() as session:
            ticket, _order = _verified_ticket_order(session, state)
            card = build_status_card(TicketStatus.ESCALATED)
            message_service.add_agent_card_message(
                session, ticket.id, card, f"{state['run_id']}:escalated", clock
            )
        return {"run_status": "escalated"}

    def draft_proposal(state: WorkflowState) -> dict[str, object]:
        if state.get("eligibility_outcome") is not EligibilityOutcome.ELIGIBLE:
            return {"run_status": "failed", "error_details": {"reason_code": "DRAFT_NOT_ELIGIBLE"}}
        with session_factory() as session:
            ticket, _order = _verified_ticket_order(session, state)
            tool_services = AgentToolServices(session, shipping, embedding, clock)
            context = tool_services.build_context(
                UUID(state["authenticated_user_id"]), ticket.display_id
            )
            built_tools = build_agent_tools("investigation", context, tool_services)
            tools = tuple(
                AuditedReadTool(cast("ReadOnlyTool", tool), session_factory, clock, state["run_id"])
                for tool in built_tools
            )
            policy_refs = frozenset(
                _policy_ref(item) for item in state.get("policy_references", [])
            )
            evidence_refs = frozenset(
                value for value in state.get("evidence_references", []) if isinstance(value, str)
            )
            verified = VerifiedEligibility(
                EligibilityOutcome.ELIGIBLE,
                state.get("computed_amount_paise"),
                evidence_refs,
                policy_refs,
            )
            baseline = run_single_agent(
                llm,
                customer_message=state.get("customer_message", ""),
                selected_category=ComplaintCategory(ticket.category),
                verified=verified,
                tools=tools,
                max_tool_rounds=settings.max_agent_tool_rounds,
            )
            if baseline.failure is not None or baseline.draft is None:
                error_details: dict[str, object] = {
                    "reason_code": (
                        baseline.failure.value if baseline.failure else "DRAFT_MISSING"
                    )
                }
                if baseline.reference_failure_category is not None:
                    error_details["reference_failure_category"] = (
                        baseline.reference_failure_category.value
                    )
                    error_details["offending_reference_count"] = (
                        baseline.offending_reference_count
                    )
                return {
                    "run_status": "failed",
                    "model_call_count": budget.calls_used,
                    "error_details": error_details,
                }
            card = build_refund_proposal_card(baseline.amount_paise or 0)
            message_service.add_agent_card_message(
                session, ticket.id, card, f"{state['run_id']}:refund-proposal", clock
            )
            return {
                "proposal_draft": baseline.draft.model_dump(mode="json"),
                "model_call_count": budget.calls_used,
            }

    def validate_proposal(state: WorkflowState) -> dict[str, object]:
        draft = state.get("proposal_draft")
        if (
            not isinstance(draft, dict)
            or state.get("eligibility_outcome") is not EligibilityOutcome.ELIGIBLE
        ):
            return {
                "run_status": "failed",
                "error_details": {"reason_code": "DRAFT_VALIDATION_FAILED"},
            }
        return {}

    def save_proposal(state: WorkflowState) -> dict[str, object]:
        with session_factory() as session:
            saved = proposal_service.save_validated_proposal(session, state, clock)
        return {
            "proposal_id": str(saved.proposal_id),
            "approval_id": str(saved.approval_id),
        }

    def finish(_state: WorkflowState) -> dict[str, object]:
        return {}

    def execute_refund(state: WorkflowState) -> dict[str, object]:
        if payment is None:
            return {
                "run_status": RunStatus.FAILED.value,
                "error_details": {"reason_code": "PAYMENT_CLIENT_UNAVAILABLE"},
            }
        approval_value = state.get("approval_resume_id") or state.get("approval_id")
        if not isinstance(approval_value, str):
            return {
                "run_status": RunStatus.FAILED.value,
                "error_details": {"reason_code": "APPROVAL_RESUME_INVALID"},
            }
        with session_factory() as session:
            result = refund_service.execute_approved_refund(
                session, UUID(approval_value), payment, clock
            )
        return {
            "run_status": result.run_status.value,
            "execution_status": result.operation.status,
            "provider_called": result.provider_called,
            "ticket_update_pending": not result.ticket_updated,
        }

    return {
        "load_context": load_context,
        "classify": classify,
        "gather_facts": gather_facts,
        "retrieve_policy": retrieve_policy_node,
        "run_rules": run_rules,
        "ask_customer": ask_customer,
        "wait_for_customer": wait_for_customer,
        "answer_only": answer_only,
        "escalate": escalate,
        "draft_proposal": draft_proposal,
        "validate_proposal": validate_proposal,
        "save_proposal": save_proposal,
        "wait_for_approval": wait_for_approval,
        "execute_refund": execute_refund,
        "finish": finish,
    }


def _verified_ticket_order(session: Session, state: WorkflowState) -> tuple[Ticket, Order]:
    customer_id = UUID(state["customer_id"])
    ticket = ticket_for_customer_context(
        session,
        customer_id,
        UUID(state["ticket_id"]),
        UUID(state["order_id"]),
    )
    order = order_for_customer_context(session, customer_id, UUID(state["order_id"]), ticket.id)
    return ticket, order


def _latest_customer_message(messages: tuple[Message, ...]) -> Message | None:
    return next(
        (
            message
            for message in reversed(messages)
            if message.sender_role == MessageSenderRole.CUSTOMER.value
        ),
        None,
    )


def _order_data(
    session: Session, order: Order, shipping: WorkflowShippingClient
) -> tuple[OrderData, TrackingResult | None]:
    items = tuple(order_repository.items_for_order(session, order.id))
    tracking: TrackingResult | None
    try:
        tracking = shipping.get_tracking(order.display_id)
    except ProviderClientError:
        # The card explicitly carries the fixed shipping limitation; it never guesses status.
        tracking = None
    data = OrderData(
        display_id=order.display_id,
        order_status=order.status,
        shipment_status=tracking.status if tracking else SHIPPING_LIMITATION,
        carrier=tracking.carrier if tracking else "Unavailable",
        tracking_reference=tracking.tracking_reference if tracking else "Unavailable",
        estimated_delivery=tracking.estimated_delivery if tracking else None,
        currency="INR",
        paid_amount_minor=order.paid_amount_minor,
        items=tuple(
            OrderItemData(
                product_name=item.product_name,
                quantity=item.quantity,
                paid_amount_minor=item.paid_amount_minor,
            )
            for item in items
        ),
    )
    return data, tracking


def _status_for_outcome(outcome: object) -> TicketStatus:
    if outcome is EligibilityOutcome.INELIGIBLE:
        return TicketStatus.NOT_ELIGIBLE
    if outcome is EligibilityOutcome.NOT_YET_ELIGIBLE:
        return TicketStatus.WAITING
    return TicketStatus.ESCALATED


def _policy_ref(value: object) -> str:
    if not isinstance(value, dict):
        return ""
    parts = (value.get("document"), value.get("version"), value.get("section"))
    return ":".join(part for part in parts if isinstance(part, str))
