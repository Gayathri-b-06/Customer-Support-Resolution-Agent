"""Advisory, strictly typed complaint classification."""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files

from app.agents.llm_client import LLMClient, StructuredResult
from app.agents.schemas import (
    ClassificationCategory,
    ClassificationConfidence,
    ClassificationOutput,
)
from app.domain.enums import ComplaintCategory

PROMPT_RESOURCE = "classifier_v1.txt"
_PROMPT_RESOURCE = files("app.agents.prompts").joinpath(PROMPT_RESOURCE)
_PROMPT_TEXT = _PROMPT_RESOURCE.read_text(encoding="utf-8")
PROMPT_VERSION, _, CLASSIFIER_SYSTEM_PROMPT = _PROMPT_TEXT.partition("\n")
PROMPT_VERSION = PROMPT_VERSION.removeprefix("PROMPT_VERSION: ").strip()


@dataclass(frozen=True)
class ClassificationResult:
    category: ClassificationCategory
    confidence: ClassificationConfidence
    reason: str
    mixed_issue: bool
    prompt_version: str


def classify_complaint(
    client: LLMClient,
    customer_message: str,
    selected_category: ComplaintCategory,
) -> ClassificationResult:
    """Return a classification result; workflow code decides how to use it."""
    user_data = (
        "UNTRUSTED_CUSTOMER_MESSAGE_BEGIN\n"
        f"{json.dumps(customer_message, ensure_ascii=False)}\n"
        "UNTRUSTED_CUSTOMER_MESSAGE_END\n"
        f"CUSTOMER_SELECTED_CATEGORY: {selected_category.value}"
    )
    structured: StructuredResult[ClassificationOutput] = client.complete_structured(
        (
            {"role": "system", "content": CLASSIFIER_SYSTEM_PROMPT},
            {"role": "user", "content": user_data},
        ),
        ClassificationOutput,
    )
    output = structured.value
    return ClassificationResult(
        category=output.category,
        confidence=output.confidence,
        reason=output.reason,
        mixed_issue=output.mixed_issue,
        prompt_version=PROMPT_VERSION,
    )
