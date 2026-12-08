"""Workflow graph behavior with injected, deterministic node handlers."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.domain.enums import ComplaintCategory, EligibilityOutcome
from app.workflows.graph import (
    WorkflowContextMutationError,
    WorkflowStepLimitExceeded,
    build_workflow_graph,
    invoke_workflow,
)
from app.workflows.nodes.phase3_stubs import save_proposal_stub, wait_for_approval_stub
from app.workflows.nodes.wait_for_customer import wait_for_customer
from app.workflows.state import WorkflowState

WorkflowHandler = Callable[[WorkflowState], dict[str, object]]


def _handlers(
    trace: list[str],
    *,
    run_rules: WorkflowHandler | None = None,
    gather_facts: WorkflowHandler | None = None,
) -> dict[str, WorkflowHandler]:
    def mark(name: str, patch: dict[str, object] | None = None) -> WorkflowHandler:
        def handler(_state: WorkflowState) -> dict[str, object]:
            trace.append(name)
            return patch or {}

        return handler

    return {
        "load_context": mark("load_context"),
        "classify": mark("classify"),
        "gather_facts": gather_facts or mark("gather_facts"),
        "retrieve_policy": mark("retrieve_policy"),
        "run_rules": run_rules or mark("run_rules"),
        "ask_customer": mark("ask_customer", {"pending_question": "Which order?"}),
        "wait_for_customer": wait_for_customer,
        "answer_only": mark("answer_only"),
        "escalate": mark("escalate"),
        "draft_proposal": mark("draft_proposal", {"proposal_draft": {"synthetic": True}}),
        "validate_proposal": mark("validate_proposal"),
        "save_proposal": save_proposal_stub,
        "wait_for_approval": wait_for_approval_stub,
        "execute_refund": lambda _state: {"run_status": "not_implemented_until_phase3"},
        "finish": mark("finish"),
    }


def test_order_status_finishes_after_rules_without_draft_or_phase3_nodes() -> None:
    trace: list[str] = []

    def rules(_state: WorkflowState) -> dict[str, object]:
        trace.append("run_rules")
        return {"eligibility_outcome": EligibilityOutcome.INELIGIBLE}

    graph = build_workflow_graph(_handlers(trace, run_rules=rules), max_workflow_steps=25)
    result = invoke_workflow(
        graph,
        {
            "run_id": "synthetic-order-status-run",
            "complaint_category": ComplaintCategory.ORDER_STATUS,
            "step_count": 0,
        },
        run_id="synthetic-order-status-run",
    )

    assert not isinstance(result, WorkflowStepLimitExceeded)
    assert result["run_status"] == "completed"
    assert trace == [
        "load_context",
        "classify",
        "gather_facts",
        "retrieve_policy",
        "run_rules",
        "answer_only",
        "finish",
    ]
    assert "draft_proposal" not in trace
    assert "save_proposal" not in trace
    assert "wait_for_approval" not in trace


def test_eligible_proposal_stubs_stop_as_not_implemented_without_side_effects() -> None:
    state: WorkflowState = {"eligibility_outcome": EligibilityOutcome.ELIGIBLE}

    saved = save_proposal_stub(state)
    waited = wait_for_approval_stub(cast(WorkflowState, saved))

    assert saved["run_status"] == "not_implemented_until_phase3"
    assert waited["run_status"] == "not_implemented_until_phase3"
    assert "proposed_action_id" not in saved
    assert "approval_id" not in waited


def test_eligible_graph_stops_with_phase3_status_after_no_write_stubs() -> None:
    trace: list[str] = []

    def rules(_state: WorkflowState) -> dict[str, object]:
        trace.append("run_rules")
        return {"eligibility_outcome": EligibilityOutcome.ELIGIBLE}

    graph = build_workflow_graph(_handlers(trace, run_rules=rules), max_workflow_steps=25)
    result = invoke_workflow(
        graph,
        {
            "run_id": "synthetic-phase3-stub-run",
            "complaint_category": ComplaintCategory.REFUND_REQUEST,
            "step_count": 0,
        },
        run_id="synthetic-phase3-stub-run",
    )

    assert not isinstance(result, WorkflowStepLimitExceeded)
    assert result["run_status"] == "not_implemented_until_phase3"
    assert "proposed_action_id" not in result
    assert "approval_id" not in result
    assert trace == [
        "load_context",
        "classify",
        "gather_facts",
        "retrieve_policy",
        "run_rules",
        "draft_proposal",
        "validate_proposal",
        "finish",
    ]


def test_failed_proposal_draft_escalates_without_saving_proposal_or_approval() -> None:
    trace: list[str] = []
    persisted_records: list[str] = []

    def rules(_state: WorkflowState) -> dict[str, object]:
        trace.append("run_rules")
        return {"eligibility_outcome": EligibilityOutcome.ELIGIBLE}

    def failed_draft(_state: WorkflowState) -> dict[str, object]:
        trace.append("draft_proposal")
        return {
            "run_status": "failed",
            "error_details": {"reason_code": "DRAFT_REFERENCE_UNKNOWN"},
        }

    def save(_state: WorkflowState) -> dict[str, object]:
        trace.append("save_proposal")
        persisted_records.extend(("proposal", "approval"))
        return {"proposal_id": "synthetic-proposal", "approval_id": "synthetic-approval"}

    def escalate(_state: WorkflowState) -> dict[str, object]:
        trace.append("escalate")
        return {"run_status": "escalated"}

    handlers = _handlers(trace, run_rules=rules) | {
        "draft_proposal": failed_draft,
        "escalate": escalate,
        "save_proposal": save,
    }
    graph = build_workflow_graph(handlers, max_workflow_steps=25)

    result = invoke_workflow(
        graph,
        {
            "run_id": "synthetic-failed-draft-run",
            "complaint_category": ComplaintCategory.REFUND_REQUEST,
            "step_count": 0,
        },
        run_id="synthetic-failed-draft-run",
    )

    assert not isinstance(result, WorkflowStepLimitExceeded)
    assert result["run_status"] == "escalated"
    assert trace[-2:] == ["escalate", "finish"]
    assert "save_proposal" not in trace
    assert persisted_records == []


def test_invalid_proposal_validation_escalates_without_saving_proposal_or_approval() -> None:
    trace: list[str] = []
    persisted_records: list[str] = []

    def rules(_state: WorkflowState) -> dict[str, object]:
        trace.append("run_rules")
        return {"eligibility_outcome": EligibilityOutcome.ELIGIBLE}

    def invalid_validation(_state: WorkflowState) -> dict[str, object]:
        trace.append("validate_proposal")
        return {
            "run_status": "failed",
            "error_details": {"reason_code": "DRAFT_VALIDATION_FAILED"},
        }

    def save(_state: WorkflowState) -> dict[str, object]:
        trace.append("save_proposal")
        persisted_records.extend(("proposal", "approval"))
        return {"proposal_id": "synthetic-proposal", "approval_id": "synthetic-approval"}

    def escalate(_state: WorkflowState) -> dict[str, object]:
        trace.append("escalate")
        return {"run_status": "escalated"}

    handlers = _handlers(trace, run_rules=rules) | {
        "escalate": escalate,
        "validate_proposal": invalid_validation,
        "save_proposal": save,
    }
    graph = build_workflow_graph(handlers, max_workflow_steps=25)

    result = invoke_workflow(
        graph,
        {
            "run_id": "synthetic-invalid-draft-run",
            "complaint_category": ComplaintCategory.REFUND_REQUEST,
            "step_count": 0,
        },
        run_id="synthetic-invalid-draft-run",
    )

    assert not isinstance(result, WorkflowStepLimitExceeded)
    assert result["run_status"] == "escalated"
    assert trace[-2:] == ["escalate", "finish"]
    assert "save_proposal" not in trace
    assert persisted_records == []


def test_interrupt_resumes_and_repeats_only_pure_wait_node() -> None:
    trace: list[str] = []
    rule_results = iter(
        (
            {"eligibility_outcome": EligibilityOutcome.NEEDS_INFORMATION},
            {"eligibility_outcome": EligibilityOutcome.INELIGIBLE},
        )
    )

    def rules(_state: WorkflowState) -> dict[str, object]:
        trace.append("run_rules")
        return cast(dict[str, object], next(rule_results))

    handlers = _handlers(trace, run_rules=rules)
    graph = build_workflow_graph(handlers, checkpointer=InMemorySaver(), max_workflow_steps=25)
    paused = invoke_workflow(
        graph,
        {
            "run_id": "synthetic-interrupt-resume",
            "complaint_category": ComplaintCategory.REFUND_REQUEST,
            "step_count": 0,
        },
        run_id="synthetic-interrupt-resume",
    )
    resumed = invoke_workflow(
        graph,
        Command(resume="Synthetic order reference"),
        run_id="synthetic-interrupt-resume",
    )

    assert not isinstance(paused, WorkflowStepLimitExceeded)
    assert not isinstance(resumed, WorkflowStepLimitExceeded)
    assert paused["pending_question"] == "Which order?"
    assert resumed["customer_reply"] == "Synthetic order reference"
    assert trace.count("ask_customer") == 1
    assert trace.count("run_rules") == 2
    assert resumed["eligibility_outcome"] is EligibilityOutcome.INELIGIBLE


def test_step_limit_returns_typed_stop_before_running_next_node() -> None:
    trace: list[str] = []
    graph = build_workflow_graph(_handlers(trace), max_workflow_steps=3)

    result = invoke_workflow(
        graph,
        {
            "run_id": "synthetic-step-limit-run",
            "complaint_category": ComplaintCategory.REFUND_REQUEST,
            "step_count": 0,
        },
        run_id="synthetic-step-limit-run",
    )

    assert isinstance(result, WorkflowStepLimitExceeded)
    assert result.stop_reason == "MAX_WORKFLOW_STEPS_EXCEEDED"
    assert result.workflow_state["step_count"] == 3
    assert len(trace) == 3


def test_nodes_cannot_change_the_code_owned_run_context() -> None:
    trace: list[str] = []

    def mutate_context(state: WorkflowState) -> dict[str, object]:
        state["customer_id"] = "another-customer"
        return {}

    graph = build_workflow_graph(
        _handlers(trace) | {"load_context": mutate_context},
        max_workflow_steps=25,
    )

    with pytest.raises(WorkflowContextMutationError) as raised:
        invoke_workflow(
            graph,
            {
                "run_id": "synthetic-context-run",
                "customer_id": "signed-in-customer",
                "complaint_category": ComplaintCategory.REFUND_REQUEST,
                "step_count": 0,
            },
            run_id="synthetic-context-run",
        )

    assert raised.value.reason_code == "WORKFLOW_CONTEXT_MUTATION"


def test_checkpoint_thread_id_must_match_the_state_run_id() -> None:
    trace: list[str] = []
    graph = build_workflow_graph(_handlers(trace), max_workflow_steps=25)

    with pytest.raises(ValueError, match="run_id must match"):
        invoke_workflow(
            graph,
            {
                "run_id": "synthetic-state-run",
                "complaint_category": ComplaintCategory.REFUND_REQUEST,
                "step_count": 0,
            },
            run_id="different-thread-run",
        )
