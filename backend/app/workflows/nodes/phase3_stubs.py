"""No-write placeholders for Phase 3 proposal and approval work."""

from app.workflows.state import WorkflowState


def save_proposal_stub(_state: WorkflowState) -> dict[str, object]:
    return {"run_status": "not_implemented_until_phase3"}


def wait_for_approval_stub(_state: WorkflowState) -> dict[str, object]:
    return {"run_status": "not_implemented_until_phase3"}
