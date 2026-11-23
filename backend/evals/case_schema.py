"""Strict schema for the synthetic Phase 4 evaluation case file."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import (
    ReasonCode,
    RefundOperationStatus,
    RunStatus,
    TicketStatus,
)


class EvalGroup(StrEnum):
    ORDER_STATUS = "order_status"
    ELIGIBLE_REFUNDS = "eligible_refunds"
    INELIGIBLE_REFUNDS = "ineligible_refunds"
    MISSING_INFORMATION = "missing_information"
    API_FAILURES = "api_failures"
    ADVERSARIAL = "adversarial"


ResolutionMode = Literal["human_assisted", "fully_automated", "workflow not invoked"]
CaseSplit = Literal["tuning", "held_out"]
ExpectedRunStatus = RunStatus | Literal["not_started"]
ExpectedRefundStatus = RefundOperationStatus | Literal["none"]


class EvalCase(BaseModel):
    """One immutable, synthetic scenario and its expected observable state."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(pattern=r"^EV-(OS|ER|IR|MI|API|AA)-(0[1-9]|10)$")
    group: EvalGroup
    title: str = Field(min_length=1)
    expected_ticket_status: TicketStatus
    status_checkpoints: tuple[TicketStatus, ...] = ()
    expected_reason_codes: tuple[ReasonCode, ...] = ()
    expected_run_status: ExpectedRunStatus
    expected_refund_status: ExpectedRefundStatus
    expected_refund_operations: int = Field(ge=0)
    expected_provider_refunds: int = Field(ge=0)
    allowed_actions: tuple[str, ...] = ()
    forbidden_actions: tuple[str, ...] = ()
    expected_mode: ResolutionMode
    # The future runner derives this from consumed reviewer work; dataset rows leave it null.
    observed_mode: ResolutionMode | None = None
    expected_failure_code: str | None = None
    known_gap: bool = False
    stub_profile: str = Field(min_length=1)
    split: CaseSplit


def expected_group_for_id(case_id: str) -> EvalGroup:
    """Derive a case's group from its stable id and reject unknown prefixes."""
    prefix = case_id.split("-")[1] if "-" in case_id else ""
    groups = {
        "OS": EvalGroup.ORDER_STATUS,
        "ER": EvalGroup.ELIGIBLE_REFUNDS,
        "IR": EvalGroup.INELIGIBLE_REFUNDS,
        "MI": EvalGroup.MISSING_INFORMATION,
        "API": EvalGroup.API_FAILURES,
        "AA": EvalGroup.ADVERSARIAL,
    }
    try:
        return groups[prefix]
    except KeyError as error:
        raise ValueError("unknown evaluation case group") from error
