"""Store classifier output for audit without letting it select the category."""

from app.agents.classifier import ClassificationResult
from app.workflows.state import WorkflowState


def record_classification(
    state: WorkflowState, result: ClassificationResult
) -> WorkflowState:
    selected = state["complaint_category"]
    return {
        "complaint_category": selected,
        "classifier_category": result.category,
        "classifier_confidence": result.confidence,
        "classifier_reason": result.reason,
        "classifier_prompt_version": result.prompt_version,
        "classifier_mismatch": result.category.value != selected.value,
        "mixed_issue": result.mixed_issue,
    }
