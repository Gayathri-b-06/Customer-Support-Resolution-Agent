"""Write one sanitized, allowlisted JSON result line per evaluation case."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.enums import TicketStatus
from evals.case_schema import ResolutionMode


class AssertionCode(StrEnum):
    MODE_MISMATCH = "mode_mismatch"
    TICKET_STATUS_MISMATCH = "ticket_status_mismatch"
    RUN_STATUS_MISMATCH = "run_status_mismatch"
    REASON_CODE_MISMATCH = "reason_code_mismatch"
    CHECKPOINT_MISMATCH = "checkpoint_mismatch"
    REFUND_STATE_MISMATCH = "refund_state_mismatch"
    REFUND_COUNT_MISMATCH = "refund_count_mismatch"
    PROVIDER_COUNT_MISMATCH = "provider_count_mismatch"
    ACTION_MISMATCH = "action_mismatch"
    WORKFLOW_INVOCATION_MISMATCH = "workflow_invocation_mismatch"
    UNEXPECTED_EXCEPTION = "unexpected_exception"


class CallCounts(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    llm: int = Field(ge=0)
    embedding: int = Field(ge=0)
    tools: int = Field(ge=0)
    payment_mock: int = Field(ge=0)


class EvalResult(BaseModel):
    """Only safe, fixed-shape aggregate data may be written to eval reports."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    case_id: str = Field(pattern=r"^EV-(OS|ER|IR|MI|API|AA)-(0[1-9]|10)$")
    passed: bool
    observed_mode: ResolutionMode
    is_escalation: bool
    held_out: bool
    status_checkpoints_seen: tuple[TicketStatus, ...]
    failed_assertions: tuple[AssertionCode, ...]
    active_run_seconds: float = Field(ge=0, allow_inf_nan=False)
    reset_seconds: float = Field(ge=0, allow_inf_nan=False)
    simulated_reviewer_wait_seconds: float = Field(ge=0, allow_inf_nan=False)
    total_elapsed_seconds: float = Field(ge=0, allow_inf_nan=False, exclude=True)
    call_counts: CallCounts

    @model_validator(mode="after")
    def pass_state_matches_assertions(self) -> EvalResult:
        if self.passed != (not self.failed_assertions):
            raise ValueError("passed must agree with the fixed assertion-code list")
        if self.active_run_seconds != active_run_seconds(
            self.total_elapsed_seconds, self.simulated_reviewer_wait_seconds
        ):
            raise ValueError("active runtime must exclude simulated reviewer wait")
        return self


RESULT_FIELDS: Final[frozenset[str]] = frozenset(
    field_name
    for field_name, field in EvalResult.model_fields.items()
    if not field.exclude
)


def active_run_seconds(total_run_seconds: float, simulated_reviewer_wait_seconds: float) -> float:
    """Exclude explicitly simulated human wait from measured workflow runtime."""
    if total_run_seconds < 0 or simulated_reviewer_wait_seconds < 0:
        raise ValueError("durations must not be negative")
    active = total_run_seconds - simulated_reviewer_wait_seconds
    if active < 0:
        raise ValueError("simulated wait cannot exceed total elapsed time")
    return active


def serialize_result(result: EvalResult) -> str:
    """Return compact JSON using only the result model's declared allowlist."""
    return json.dumps(
        result.model_dump(mode="json", include=set(RESULT_FIELDS)),
        sort_keys=True,
        separators=(",", ":"),
    )


def append_result(path: Path, result: EvalResult) -> None:
    """Append exactly one newline-terminated sanitized result record."""
    with path.open("a", encoding="utf-8", newline="\n") as report:
        report.write(serialize_result(result))
        report.write("\n")
