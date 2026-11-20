"""Interrupt for a persisted approval decision without performing side effects."""

from collections.abc import Mapping

from langgraph.types import interrupt

from app.workflows.state import WorkflowState

P3_4_NOT_IMPLEMENTED = "not_implemented_until_p3_4"


class InvalidApprovalResume(ValueError):
    """The graph was resumed without a code-verified approved decision."""

    reason_code = "APPROVAL_RESUME_INVALID"


def wait_for_approval(state: WorkflowState) -> dict[str, object]:
    """Pause at the approval checkpoint; after approval, stop before P3-4 work."""
    approval_id = state.get("approval_id")
    if not isinstance(approval_id, str) or not approval_id:
        raise InvalidApprovalResume("approval identifier is unavailable")

    saved_decision = interrupt({"kind": "approval", "approval_id": approval_id})
    if (
        not isinstance(saved_decision, Mapping)
        or saved_decision.get("approval_id") != approval_id
        or saved_decision.get("decision") != "approve"
    ):
        raise InvalidApprovalResume("stored approval decision is invalid")

    return {
        "run_status": P3_4_NOT_IMPLEMENTED,
        "approval_resume_id": approval_id,
    }
