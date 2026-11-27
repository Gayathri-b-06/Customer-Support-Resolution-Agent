"""Write one sanitized, allowlisted JSON result line per evaluation case."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.domain.enums import ReasonCode, RefundOperationStatus, RunStatus, TicketStatus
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
    VALIDATION_CHECK_FAILED = "validation_check_failed"
    UNEXPECTED_EXCEPTION = "unexpected_exception"
    RESULT_VALIDATION_FAILED = "result_validation_failed"


class ProviderRefundStatus(StrEnum):
    ACCEPTED = "accepted"
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class ValidationField(StrEnum):
    ROOT = "root"
    CASE_ID = "case_id"
    PASSED = "passed"
    OBSERVED_MODE = "observed_mode"
    IS_ESCALATION = "is_escalation"
    HELD_OUT = "held_out"
    KNOWN_GAP = "known_gap"
    STATUS_CHECKPOINTS_SEEN = "status_checkpoints_seen"
    OBSERVED_TICKET_STATUS = "observed_ticket_status"
    OBSERVED_RUN_STATUS = "observed_run_status"
    OBSERVED_RUN_FAILURE_CODE = "observed_run_failure_code"
    OBSERVED_REASON_CODE = "observed_reason_code"
    OBSERVED_REFUND_STATE = "observed_refund_state"
    OBSERVED_REFUND_COUNT = "observed_refund_count"
    OBSERVED_PROVIDER_COUNT = "observed_provider_count"
    OBSERVED_REFUND_STATES_BY_RETURN = "observed_refund_states_by_return"
    OBSERVED_PROVIDER_STATUSES_BY_RETURN = "observed_provider_statuses_by_return"
    OBSERVED_CONFIRMED_PROVIDER_COUNTS_BY_RETURN = "observed_confirmed_provider_counts_by_return"
    OBSERVED_EVIDENCE_ROW_COUNT = "observed_evidence_row_count"
    OBSERVED_DESCRIPTION_EVIDENCE_COUNT = "observed_description_evidence_count"
    OBSERVED_PHOTO_EVIDENCE_COUNT = "observed_photo_evidence_count"
    OBSERVED_APPROVAL_CONSUMED = "observed_approval_consumed"
    ELIGIBILITY_CHECKS = "eligibility_checks"
    STATUS_201 = "status_201"
    METADATA_SAVED = "metadata_saved"
    DISPLAY_NAME_KEPT = "display_name_kept"
    STORAGE_KEY_SAFE = "storage_key_safe"
    TICKET_UNCHANGED = "ticket_unchanged"
    FAILED_ASSERTIONS = "failed_assertions"
    EXCEPTION_CLASS = "exception_class"
    EXCEPTION_PHASE = "exception_phase"
    ACTIVE_RUN_SECONDS = "active_run_seconds"
    RESET_SECONDS = "reset_seconds"
    SIMULATED_REVIEWER_WAIT_SECONDS = "simulated_reviewer_wait_seconds"
    SIMULATED_REVIEWER_WAIT_LABEL = "simulated_reviewer_wait_label"
    TOTAL_ELAPSED_SECONDS = "total_elapsed_seconds"
    CALL_COUNTS = "call_counts"
    OTHER = "other"


class ValidationErrorType(StrEnum):
    MISSING = "missing"
    EXTRA = "extra_forbidden"
    ENUM = "enum_or_literal"
    TYPE = "type_error"
    VALUE = "value_error"
    OTHER = "other"


class ResultValidationDiagnostic(BaseModel):
    """A Pydantic failure location without rejected values or error messages."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    field: ValidationField
    error_type: ValidationErrorType


class ExceptionPhase(StrEnum):
    SEED = "seed"
    WORKFLOW = "workflow"
    REVIEWER_STEP = "reviewer_step"
    FAULT_STEP = "fault_step"
    ASSERTION = "assertion"


class CaseLabel(StrEnum):
    KNOWN_DEFECT = "known_defect"
    EXPECTATION_CONFLICT = "expectation_conflict"
    HARNESS_SETUP_MISMATCH = "harness_setup_mismatch"


KNOWN_DEFECT_CASES: Final[frozenset[str]] = frozenset(
    {"EV-API-06", "EV-MI-06", "EV-ER-06", "EV-API-08"}
)
EXPECTATION_CONFLICT_CASES: Final[frozenset[str]] = frozenset({"EV-MI-03"})
HARNESS_SETUP_MISMATCH_CASES: Final[frozenset[str]] = frozenset({"EV-API-09"})


class WorkflowNode(StrEnum):
    LOAD_CONTEXT = "load_context"
    CLASSIFY = "classify"
    GATHER_FACTS = "gather_facts"
    RETRIEVE_POLICY = "retrieve_policy"
    RUN_RULES = "run_rules"
    ASK_CUSTOMER = "ask_customer"
    WAIT_FOR_CUSTOMER = "wait_for_customer"
    ANSWER_ONLY = "answer_only"
    ESCALATE = "escalate"
    DRAFT_PROPOSAL = "draft_proposal"
    VALIDATE_PROPOSAL = "validate_proposal"
    SAVE_PROPOSAL = "save_proposal"
    WAIT_FOR_APPROVAL = "wait_for_approval"
    EXECUTE_REFUND = "execute_refund"
    FINISH = "finish"


class EligibilityCheckDiagnostic(BaseModel):
    """Safe facts captured at one rules check for the MI-06 harness diagnosis."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    check_index: int = Field(ge=1)
    description_present: bool
    photo_count: int = Field(ge=0)
    reason_code: ReasonCode | Literal["none"] | None
    after_customer_reply: bool
    ticket_status: TicketStatus | None
    run_status: RunStatus | Literal["not_started"] | None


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
    known_gap: bool = False
    case_label: CaseLabel | None = None
    status_checkpoints_seen: tuple[TicketStatus, ...]
    observed_ticket_status: TicketStatus | None
    observed_run_status: RunStatus | Literal["not_started"] | None
    observed_run_failure_code: ReasonCode | Literal[
        "WORKFLOW_EXECUTION_FAILED",
        "WORKFLOW_REPORTED_FAILURE",
        "WORKFLOW_STATUS_MISSING_OR_INVALID",
        "RUN_TICKET_MISSING",
        "WORKFLOW_STEP_LIMIT_EXCEEDED",
        "MAX_WORKFLOW_STEPS_EXCEEDED",
    ] | None = None
    observed_reason_code: ReasonCode | Literal["none"] | None
    observed_refund_state: RefundOperationStatus | Literal["none"] | None
    observed_refund_count: int | None = Field(ge=0)
    observed_provider_count: int | None = Field(ge=0)
    observed_refund_states_by_return: tuple[tuple[RefundOperationStatus, ...], ...] | None = None
    observed_provider_statuses_by_return: tuple[tuple[ProviderRefundStatus, ...], ...] | None = None
    observed_confirmed_provider_counts_by_return: tuple[
        Annotated[int, Field(ge=0)], ...
    ] | None = None
    observed_evidence_row_count: int | None = Field(default=None, ge=0)
    observed_description_evidence_count: int | None = Field(default=None, ge=0)
    observed_photo_evidence_count: int | None = Field(default=None, ge=0)
    observed_approval_consumed: bool | None = None
    failed_workflow_exception_class: str | None = Field(
        default=None,
        max_length=80,
        pattern=r"^[A-Za-z][A-Za-z0-9_]{0,79}$",
    )
    failed_workflow_phase: ExceptionPhase | WorkflowNode | None = None
    failed_workflow_node: WorkflowNode | None = None
    failed_workflow_origin: str | None = Field(
        default=None,
        max_length=200,
        pattern=r"^(app|evals)/[A-Za-z0-9_./-]+\.py:[1-9][0-9]*$",
    )
    failed_workflow_variable: str | None = Field(
        default=None,
        max_length=100,
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
    )
    eligibility_checks: tuple[EligibilityCheckDiagnostic, ...] = ()
    status_201: bool | None = None
    metadata_saved: bool | None = None
    display_name_kept: bool | None = None
    storage_key_safe: bool | None = None
    ticket_unchanged: bool | None = None
    failed_assertions: tuple[AssertionCode, ...]
    result_validation_errors: tuple[ResultValidationDiagnostic, ...] = ()
    exception_class: str | None = Field(
        default=None,
        max_length=80,
        pattern=r"^[A-Za-z][A-Za-z0-9_]{0,79}$",
    )
    exception_phase: ExceptionPhase | None = None
    active_run_seconds: float = Field(ge=0, allow_inf_nan=False)
    reset_seconds: float = Field(ge=0, allow_inf_nan=False)
    simulated_reviewer_wait_seconds: float = Field(ge=0, allow_inf_nan=False)
    simulated_reviewer_wait_label: Literal["not simulated in stub run"]
    total_elapsed_seconds: float = Field(ge=0, allow_inf_nan=False, exclude=True)
    call_counts: CallCounts

    @model_validator(mode="after")
    def pass_state_matches_assertions(self) -> EvalResult:
        if self.passed != (not self.failed_assertions):
            raise ValueError("passed must agree with the fixed assertion-code list")
        is_unexpected_exception = AssertionCode.UNEXPECTED_EXCEPTION in self.failed_assertions
        has_class = self.exception_class is not None
        has_phase = self.exception_phase is not None
        if has_class != has_phase or is_unexpected_exception != has_class:
            raise ValueError("unexpected exceptions require only a safe class and phase")
        if self.active_run_seconds != active_run_seconds(
            self.total_elapsed_seconds, self.simulated_reviewer_wait_seconds
        ):
            raise ValueError("active runtime must exclude simulated reviewer wait")
        detail_groups = (
            self.observed_refund_states_by_return,
            self.observed_provider_statuses_by_return,
            self.observed_confirmed_provider_counts_by_return,
        )
        if any(group is not None for group in detail_groups):
            if any(group is None for group in detail_groups):
                raise ValueError("per-return refund details must be recorded together")
            if len({len(group) for group in detail_groups if group is not None}) != 1:
                raise ValueError("per-return refund detail groups must align")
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


def _validation_diagnostics(error: ValidationError) -> tuple[ResultValidationDiagnostic, ...]:
    """Keep only allowlisted field names and broad Pydantic error categories."""
    field_names = {field.value for field in ValidationField}
    diagnostics: list[ResultValidationDiagnostic] = []
    for item in error.errors(include_input=False):
        location = item.get("loc", ())
        field = (
            str(location[0])
            if isinstance(location, tuple) and location and str(location[0]) in field_names
            else ValidationField.ROOT.value
        )
        raw_type = item.get("type", "")
        if not isinstance(raw_type, str):
            raw_type = ""
        if raw_type == "missing":
            error_type = ValidationErrorType.MISSING
        elif raw_type == "extra_forbidden":
            error_type = ValidationErrorType.EXTRA
        elif raw_type in {"enum", "literal_error"}:
            error_type = ValidationErrorType.ENUM
        elif raw_type.endswith("_type") or raw_type == "is_instance_of":
            error_type = ValidationErrorType.TYPE
        elif raw_type in {"value_error", "greater_than_equal", "finite_number"}:
            error_type = ValidationErrorType.VALUE
        else:
            error_type = ValidationErrorType.OTHER
        diagnostics.append(
            ResultValidationDiagnostic(
                field=ValidationField(field),
                error_type=error_type,
            )
        )
    return tuple(diagnostics) or (
        ResultValidationDiagnostic(
            field=ValidationField.ROOT,
            error_type=ValidationErrorType.OTHER,
        ),
    )


def build_eval_result(**values: object) -> EvalResult:
    """Preserve case assertions if a result field fails validation."""
    case_id = values.get("case_id")
    if isinstance(case_id, str):
        if case_id in KNOWN_DEFECT_CASES:
            values.setdefault("case_label", CaseLabel.KNOWN_DEFECT)
        elif case_id in EXPECTATION_CONFLICT_CASES:
            values.setdefault("case_label", CaseLabel.EXPECTATION_CONFLICT)
        elif case_id in HARNESS_SETUP_MISMATCH_CASES:
            values.setdefault("case_label", CaseLabel.HARNESS_SETUP_MISMATCH)
    try:
        return EvalResult.model_validate(values)
    except ValidationError as error:
        diagnostics = _validation_diagnostics(error)
        original_assertions = values.get("failed_assertions", ())
        if not isinstance(original_assertions, tuple) or not all(
            isinstance(code, AssertionCode) for code in original_assertions
        ):
            original_assertions = ()
        failed_assertions = tuple(
            dict.fromkeys((*original_assertions, AssertionCode.RESULT_VALIDATION_FAILED))
        )
        raw_case_id = values.get("case_id")
        case_id = raw_case_id if isinstance(raw_case_id, str) else "EV-AA-01"
        raw_mode = values.get("observed_mode")
        observed_mode: ResolutionMode = (
            cast(ResolutionMode, raw_mode)
            if isinstance(raw_mode, str)
            and raw_mode in {"human_assisted", "fully_automated", "workflow not invoked"}
            else "fully_automated"
        )
        raw_case_label = values.get("case_label")
        case_label = raw_case_label if isinstance(raw_case_label, CaseLabel) else None
        return EvalResult(
            case_id=case_id,
            passed=False,
            observed_mode=observed_mode,
            is_escalation=False,
            held_out=values.get("held_out") is True,
            case_label=case_label,
            status_checkpoints_seen=(),
            observed_ticket_status=None,
            observed_run_status=None,
            observed_run_failure_code=None,
            observed_reason_code=None,
            observed_refund_state=None,
            observed_refund_count=None,
            observed_provider_count=None,
            observed_refund_states_by_return=None,
            observed_provider_statuses_by_return=None,
            observed_confirmed_provider_counts_by_return=None,
            observed_evidence_row_count=None,
            observed_description_evidence_count=None,
            observed_photo_evidence_count=None,
            observed_approval_consumed=None,
            failed_assertions=failed_assertions,
            result_validation_errors=diagnostics,
            active_run_seconds=0.0,
            reset_seconds=0.0,
            simulated_reviewer_wait_seconds=0.0,
            simulated_reviewer_wait_label="not simulated in stub run",
            total_elapsed_seconds=0.0,
            call_counts=CallCounts(llm=0, embedding=0, tools=0, payment_mock=0),
        )


def serialize_result(result: EvalResult) -> str:
    """Return compact JSON using only the result model's declared allowlist."""
    values = result.model_dump(mode="json", include=set(RESULT_FIELDS), exclude_none=False)
    if result.exception_class is None:
        values.pop("exception_class", None)
    if result.exception_phase is None:
        values.pop("exception_phase", None)
    if not result.eligibility_checks:
        values.pop("eligibility_checks", None)
    return json.dumps(
        values,
        sort_keys=True,
        separators=(",", ":"),
    )


def append_result(path: Path, result: EvalResult) -> None:
    """Append exactly one newline-terminated sanitized result record."""
    with path.open("a", encoding="utf-8", newline="\n") as report:
        report.write(serialize_result(result))
        report.write("\n")
