"""Build and invoke the code-owned support workflow graph."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph._node import StateNode
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer, Command

from app.workflows.routing import route_after_rules
from app.workflows.state import WorkflowState

WorkflowHandler = Callable[[WorkflowState], dict[str, object]]


def _route_after_draft(state: WorkflowState) -> str:
    if state.get("run_status") == "failed" or not isinstance(
        state.get("proposal_draft"), dict
    ):
        return "escalate"
    return "validate_proposal"


def _route_after_validation(state: WorkflowState) -> str:
    if state.get("run_status") == "failed":
        return "escalate"
    return "save_proposal"


@dataclass(frozen=True)
class WorkflowGraph:
    compiled: CompiledStateGraph[WorkflowState, None, WorkflowState, WorkflowState]
    max_workflow_steps: int


NODE_NAMES = (
    "load_context",
    "classify",
    "gather_facts",
    "retrieve_policy",
    "run_rules",
    "ask_customer",
    "wait_for_customer",
    "answer_only",
    "escalate",
    "draft_proposal",
    "validate_proposal",
    "save_proposal",
    "wait_for_approval",
    "execute_refund",
    "finish",
)
RUN_CONTEXT_KEYS = (
    "authenticated_user_id",
    "customer_id",
    "ticket_id",
    "order_id",
    "policy_date",
    "complaint_category",
    "run_id",
)


@dataclass(frozen=True)
class WorkflowStepLimitExceeded:
    """Typed stop returned before a node would exceed the configured step limit."""

    stop_reason: str
    workflow_state: WorkflowState


class _StepLimitReached(Exception):
    def __init__(self, state: WorkflowState) -> None:
        super().__init__("MAX_WORKFLOW_STEPS_EXCEEDED")
        self.state = state


class WorkflowContextMutationError(RuntimeError):
    """A node attempted to change identity or policy context after code set it."""

    reason_code = "WORKFLOW_CONTEXT_MUTATION"


class WorkflowCheckpointMissingError(RuntimeError):
    """Recovery was requested for a thread with no durable checkpoint."""

    reason_code = "WORKFLOW_CHECKPOINT_MISSING"


class WorkflowCheckpointStateError(RuntimeError):
    """A restored workflow checkpoint contains an invalid code-owned state value."""

    reason_code = "WORKFLOW_CHECKPOINT_STATE_INVALID"


def build_workflow_graph(
    handlers: Mapping[str, WorkflowHandler],
    *,
    checkpointer: Checkpointer | None = None,
    max_workflow_steps: int,
) -> WorkflowGraph:
    """Wire injected service/agent handlers; the workflow owns routing only."""
    if max_workflow_steps < 1:
        raise ValueError("max_workflow_steps must be positive")
    missing = set(NODE_NAMES) - set(handlers)
    if missing:
        raise ValueError("A workflow handler is missing")
    node_handlers = dict(handlers)
    unknown = set(node_handlers) - set(NODE_NAMES)
    if unknown:
        raise ValueError("Unknown workflow handler")

    builder = StateGraph(WorkflowState)

    def counted(name: str, handler: WorkflowHandler) -> WorkflowHandler:
        def run(state: WorkflowState) -> dict[str, object]:
            count = state.get("step_count", 0)
            if count >= max_workflow_steps:
                stopped = dict(state)
                stopped["step_count"] = count
                raise _StepLimitReached(cast(WorkflowState, stopped))
            protected_context = {key: state.get(key) for key in RUN_CONTEXT_KEYS}
            node_input = cast(WorkflowState, dict(state))
            result = handler(node_input)
            if any(node_input.get(key) != value for key, value in protected_context.items()) or any(
                key in result and result[key] != value for key, value in protected_context.items()
            ):
                raise WorkflowContextMutationError("WORKFLOW_CONTEXT_MUTATION")
            if name == "finish" and not state.get("run_status") and not result.get("run_status"):
                result = {**result, "run_status": "completed"}
            return {**result, "step_count": count + 1}

        return run

    for name in NODE_NAMES:
        builder.add_node(
            name,
            cast(StateNode[WorkflowState, None], counted(name, node_handlers[name])),
        )

    builder.add_edge(START, "load_context")
    builder.add_edge("load_context", "classify")
    builder.add_edge("classify", "gather_facts")
    builder.add_edge("gather_facts", "retrieve_policy")
    builder.add_edge("retrieve_policy", "run_rules")
    builder.add_conditional_edges(
        "run_rules",
        route_after_rules,
        {
            "draft_proposal": "draft_proposal",
            "answer_only": "answer_only",
            "ask_customer": "ask_customer",
            "escalate": "escalate",
        },
    )
    builder.add_edge("ask_customer", "wait_for_customer")
    builder.add_edge("wait_for_customer", "gather_facts")
    builder.add_edge("answer_only", "finish")
    builder.add_edge("escalate", "finish")
    builder.add_conditional_edges(
        "draft_proposal",
        _route_after_draft,
        {"validate_proposal": "validate_proposal", "escalate": "escalate"},
    )
    builder.add_conditional_edges(
        "validate_proposal",
        _route_after_validation,
        {"save_proposal": "save_proposal", "escalate": "escalate"},
    )
    builder.add_edge("save_proposal", "wait_for_approval")
    builder.add_edge("wait_for_approval", "execute_refund")
    builder.add_edge("execute_refund", "finish")
    builder.add_edge("finish", END)
    return WorkflowGraph(
        compiled=builder.compile(checkpointer=checkpointer),
        max_workflow_steps=max_workflow_steps,
    )


def invoke_workflow(
    graph: WorkflowGraph,
    initial_state: WorkflowState | Command[object] | None,
    *,
    run_id: str,
) -> WorkflowState | WorkflowStepLimitExceeded:
    """Invoke with the run id as thread id and turn step exhaustion into data."""
    if not run_id:
        raise ValueError("run_id is required")
    if isinstance(initial_state, Mapping) and initial_state.get("run_id") != run_id:
        raise ValueError("run_id must match the code-built workflow state")
    try:
        return cast(
            WorkflowState,
            graph.compiled.invoke(
                initial_state,
                {
                    "configurable": {"thread_id": run_id},
                    "recursion_limit": graph.max_workflow_steps + 1,
                },
            ),
        )
    except _StepLimitReached as stop:
        return WorkflowStepLimitExceeded(
            stop_reason="MAX_WORKFLOW_STEPS_EXCEEDED",
            workflow_state=stop.state,
        )
