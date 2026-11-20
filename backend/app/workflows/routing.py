"""Code-owned routing for workflow outcomes (PRD 7.8)."""

from app.domain.enums import ComplaintCategory, EligibilityOutcome, ReasonCode
from app.workflows.state import WorkflowState


def apply_policy_retrieval_gate(
    outcome: EligibilityOutcome, policy_references: object
) -> tuple[EligibilityOutcome, ReasonCode | None]:
    """Do not let an eligible result proceed without retrieved policy evidence."""
    if outcome is EligibilityOutcome.ELIGIBLE and not policy_references:
        return EligibilityOutcome.ESCALATE, ReasonCode.POLICY_NOT_FOUND
    return outcome, None


def route_after_rules(state: WorkflowState) -> str:
    """Route only from verified code outcomes and the customer's chosen category."""
    if state.get("complaint_category") is ComplaintCategory.ORDER_STATUS:
        return "answer_only"

    outcome = state.get("eligibility_outcome")
    routes = {
        EligibilityOutcome.ELIGIBLE: "draft_proposal",
        EligibilityOutcome.INELIGIBLE: "answer_only",
        EligibilityOutcome.NOT_YET_ELIGIBLE: "answer_only",
        EligibilityOutcome.NEEDS_INFORMATION: "ask_customer",
        EligibilityOutcome.ESCALATE: "escalate",
    }
    if outcome is None:
        return "answer_only"
    return routes[outcome]
