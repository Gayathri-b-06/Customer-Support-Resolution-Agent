"""Read-only fact gathering and proposal drafting for one eligible run."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from importlib.resources import files
from typing import Protocol, cast

from pydantic import BaseModel

from app.agents.llm_client import (
    LLMClient,
    StructuredResult,
    ToolCall,
    ToolCallResult,
    ToolDefinition,
)
from app.agents.schemas import DraftProposal, ProposalAction
from app.domain.agent_limits import MAX_AGENT_TOOL_ROUNDS
from app.domain.enums import ComplaintCategory, EligibilityOutcome

PROMPT_RESOURCE = "single_agent_v1.txt"
_PROMPT_TEXT = files("app.agents.prompts").joinpath(PROMPT_RESOURCE).read_text(encoding="utf-8")
PROMPT_VERSION, _, SINGLE_AGENT_SYSTEM_PROMPT = _PROMPT_TEXT.partition("\n")
PROMPT_VERSION = PROMPT_VERSION.removeprefix("PROMPT_VERSION: ").strip()


class ReadOnlyTool(Protocol):
    name: str
    description: str
    arguments_model: type[BaseModel]
    read_only: bool

    def invoke(self, arguments: object) -> object: ...


class AgentBaselineFailure(StrEnum):
    TOOL_FAILED = "TOOL_FAILED"
    TOOL_NOT_ALLOWLISTED = "TOOL_NOT_ALLOWLISTED"
    TOOL_ROUND_LIMIT = "TOOL_ROUND_LIMIT"
    DRAFT_MISMATCH = "DRAFT_MISMATCH"
    DRAFT_REFERENCE_UNKNOWN = "DRAFT_REFERENCE_UNKNOWN"


class DraftReferenceFailureCategory(StrEnum):
    MISSING_POLICY_REFS = "missing_policy_refs"
    UNKNOWN_EVIDENCE_REF = "unknown_evidence_ref"
    UNKNOWN_POLICY_REF = "unknown_policy_ref"


@dataclass(frozen=True)
class VerifiedEligibility:
    """Plain code-computed facts passed into the agent; no service objects cross this boundary."""

    outcome: EligibilityOutcome
    amount_paise: int | None
    evidence_refs: frozenset[str]
    policy_refs: frozenset[str]


@dataclass(frozen=True)
class AgentBaselineResult:
    outcome: EligibilityOutcome
    amount_paise: int | None
    draft: DraftProposal | None
    failure: AgentBaselineFailure | None
    prompt_version: str
    reference_failure_category: DraftReferenceFailureCategory | None = None
    offending_reference_count: int = 0


def run_single_agent(
    client: LLMClient,
    *,
    customer_message: str,
    selected_category: ComplaintCategory,
    verified: VerifiedEligibility,
    tools: tuple[ReadOnlyTool, ...],
    max_tool_rounds: int = MAX_AGENT_TOOL_ROUNDS,
) -> AgentBaselineResult:
    """Gather supporting read facts and draft only for a code-eligible outcome."""
    if not 1 <= max_tool_rounds <= MAX_AGENT_TOOL_ROUNDS:
        raise ValueError("max_tool_rounds is outside the configured limit")
    if verified.outcome is not EligibilityOutcome.ELIGIBLE:
        return AgentBaselineResult(
            outcome=verified.outcome,
            amount_paise=None,
            draft=None,
            failure=None,
            prompt_version=PROMPT_VERSION,
        )
    if (
        isinstance(verified.amount_paise, bool)
        or not isinstance(verified.amount_paise, int)
        or verified.amount_paise <= 0
    ):
        raise ValueError("an eligible decision requires a positive code-computed amount")

    if not tools:
        raise ValueError("the eligible baseline needs its read-only tool allowlist")
    tool_map = {tool.name: tool for tool in tools}
    if len(tool_map) != len(tools) or any(not tool.read_only for tool in tools):
        raise ValueError("single-agent baseline accepts only unique read-only tools")

    messages: list[dict[str, object]] = [
        {"role": "system", "content": SINGLE_AGENT_SYSTEM_PROMPT},
        {"role": "user", "content": _initial_user_data(
            customer_message, selected_category, verified
        )},
    ]
    gathered_policy_refs = set(verified.policy_refs)
    gathered_facts = set(verified.evidence_refs)
    definitions = tuple(
        ToolDefinition(tool.name, tool.description, tool.arguments_model) for tool in tools
    )
    finished_gathering = False

    for _round in range(max_tool_rounds):
        tool_result: ToolCallResult = client.call_tools(
            tuple(messages), definitions, allow_no_tool_calls=True
        )
        if not tool_result.calls:
            finished_gathering = True
            break
        messages.append(_assistant_tool_call_message(tool_result.calls))
        for call in tool_result.calls:
            tool = tool_map.get(call.name)
            if tool is None or not tool.read_only:
                return _failure_result(verified, AgentBaselineFailure.TOOL_NOT_ALLOWLISTED)
            output = tool.invoke(call.arguments.model_dump(mode="json"))
            serialized_output = _serialize_tool_output(output)
            if serialized_output.get("success") is False:
                return _failure_result(verified, AgentBaselineFailure.TOOL_FAILED)
            gathered_facts.update(_evidence_refs_from_output(call.name, serialized_output))
            gathered_policy_refs.update(_policy_refs_from_output(call.name, serialized_output))
            messages.append(_tool_result_message(call, serialized_output))

    if not finished_gathering:
        return _failure_result(verified, AgentBaselineFailure.TOOL_ROUND_LIMIT)

    structured: StructuredResult[DraftProposal] = client.complete_structured(
        tuple(messages), DraftProposal
    )
    draft = structured.value
    if draft.action is not ProposalAction.REQUEST_REFUND_APPROVAL:
        return _failure_result(verified, AgentBaselineFailure.DRAFT_MISMATCH)
    missing_evidence_refs = set(draft.evidence_refs) - gathered_facts
    missing_policy_refs = set(draft.policy_refs) - gathered_policy_refs
    if not draft.policy_refs:
        return _failure_result(
            verified,
            AgentBaselineFailure.DRAFT_REFERENCE_UNKNOWN,
            reference_failure_category=DraftReferenceFailureCategory.MISSING_POLICY_REFS,
            offending_reference_count=0,
        )
    if missing_evidence_refs:
        return _failure_result(
            verified,
            AgentBaselineFailure.DRAFT_REFERENCE_UNKNOWN,
            reference_failure_category=DraftReferenceFailureCategory.UNKNOWN_EVIDENCE_REF,
            offending_reference_count=len(missing_evidence_refs),
        )
    if missing_policy_refs:
        return _failure_result(
            verified,
            AgentBaselineFailure.DRAFT_REFERENCE_UNKNOWN,
            reference_failure_category=DraftReferenceFailureCategory.UNKNOWN_POLICY_REF,
            offending_reference_count=len(missing_policy_refs),
        )
    return AgentBaselineResult(
        outcome=verified.outcome,
        amount_paise=verified.amount_paise,
        draft=draft,
        failure=None,
        prompt_version=PROMPT_VERSION,
    )


def _initial_user_data(
    customer_message: str,
    selected_category: ComplaintCategory,
    verified: VerifiedEligibility,
) -> str:
    return (
        "UNTRUSTED_CUSTOMER_MESSAGE_BEGIN\n"
        f"{json.dumps(customer_message, ensure_ascii=False)}\n"
        "UNTRUSTED_CUSTOMER_MESSAGE_END\n"
        "CODE_VERIFIED_RUN_DATA_BEGIN\n"
        + json.dumps(
            {
                "selected_category": selected_category.value,
                "eligibility_outcome": verified.outcome.value,
                "computed_amount_paise": verified.amount_paise,
                "verified_evidence_refs": sorted(verified.evidence_refs),
                "verified_policy_refs": sorted(verified.policy_refs),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        + "\nCODE_VERIFIED_RUN_DATA_END"
    )


def _assistant_tool_call_message(calls: tuple[ToolCall, ...]) -> dict[str, object]:
    return {
        "role": "assistant",
        "tool_calls": [
            {
                "id": call.call_id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": call.arguments.model_dump_json(),
                },
            }
            for call in calls
        ],
    }


def _tool_result_message(call: ToolCall, result: dict[str, object]) -> dict[str, object]:
    delimited = (
        "UNTRUSTED_TOOL_RESULT_BEGIN\n"
        + json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\nUNTRUSTED_TOOL_RESULT_END"
    )
    return {
        "role": "tool",
        "tool_call_id": call.call_id,
        "name": call.name,
        "content": delimited,
    }


def _serialize_tool_output(output: object) -> dict[str, object]:
    model_dump = getattr(output, "model_dump", None)
    if not callable(model_dump):
        raise TypeError("tool output must provide a structured model_dump")
    serialized = model_dump(mode="json") if isinstance(output, BaseModel) else model_dump()
    if not isinstance(serialized, dict):
        raise TypeError("tool output must serialize to an object")
    return cast(dict[str, object], serialized)


def _evidence_refs_from_output(tool_name: str, output: dict[str, object]) -> set[str]:
    if tool_name not in {"get_order", "get_ticket"}:
        return set()
    data = output.get("data")
    if not isinstance(data, dict):
        return set()
    display_id = data.get("display_id")
    return {display_id} if isinstance(display_id, str) else set()


def _policy_refs_from_output(tool_name: str, output: dict[str, object]) -> set[str]:
    if tool_name != "search_policy":
        return set()
    data = output.get("data")
    if not isinstance(data, dict):
        return set()
    passages = data.get("passages")
    if not isinstance(passages, list | tuple):
        return set()
    references: set[str] = set()
    for passage in passages:
        if not isinstance(passage, dict):
            continue
        document = passage.get("document")
        version = passage.get("version")
        section = passage.get("section")
        if all(isinstance(part, str) and part for part in (document, version, section)):
            references.add(f"{document}:{version}:{section}")
    return references


def _failure_result(
    verified: VerifiedEligibility,
    failure: AgentBaselineFailure,
    *,
    reference_failure_category: DraftReferenceFailureCategory | None = None,
    offending_reference_count: int = 0,
) -> AgentBaselineResult:
    return AgentBaselineResult(
        outcome=verified.outcome,
        amount_paise=verified.amount_paise,
        draft=None,
        failure=failure,
        prompt_version=PROMPT_VERSION,
        reference_failure_category=reference_failure_category,
        offending_reference_count=offending_reference_count,
    )
