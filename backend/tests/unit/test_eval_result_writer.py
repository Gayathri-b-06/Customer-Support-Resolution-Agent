from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.enums import ReasonCode, RefundOperationStatus, RunStatus, TicketStatus
from evals.result_writer import (
    RESULT_FIELDS,
    AssertionCode,
    CallCounts,
    CaseLabel,
    EligibilityCheckDiagnostic,
    EvalResult,
    ExceptionPhase,
    ProviderRefundStatus,
    WorkflowNode,
    active_run_seconds,
    append_result,
    build_eval_result,
    serialize_result,
)


def _result_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "case_id": "EV-OS-01",
        "passed": True,
        "observed_mode": "fully_automated",
        "is_escalation": False,
        "held_out": False,
        "status_checkpoints_seen": (TicketStatus.RESOLVED,),
        "observed_ticket_status": TicketStatus.RESOLVED,
        "observed_run_status": RunStatus.COMPLETED,
        "observed_reason_code": "none",
        "observed_refund_state": "none",
        "observed_refund_count": 0,
        "observed_provider_count": 0,
        "observed_refund_states_by_return": (),
        "observed_provider_statuses_by_return": (),
        "observed_confirmed_provider_counts_by_return": (),
        "observed_evidence_row_count": None,
        "failed_assertions": (),
        "active_run_seconds": 1.5,
        "reset_seconds": 0.2,
        "simulated_reviewer_wait_seconds": 0.0,
        "simulated_reviewer_wait_label": "not simulated in stub run",
        "total_elapsed_seconds": 1.5,
        "call_counts": CallCounts(llm=0, embedding=0, tools=0, payment_mock=0),
    }
    values.update(overrides)
    return values


def _result(**overrides: object) -> EvalResult:
    return EvalResult.model_validate(_result_values(**overrides))


def test_result_contains_only_the_allowlisted_fields_and_enum_assertions() -> None:
    line = serialize_result(_result())
    parsed = json.loads(line)
    assert set(parsed).issubset(RESULT_FIELDS)
    assert "exception_class" not in parsed
    assert "exception_phase" not in parsed
    assert "prompt" not in line
    assert {
        "observed_ticket_status",
        "observed_run_status",
        "observed_run_failure_code",
        "observed_reason_code",
        "observed_refund_state",
        "observed_refund_count",
        "observed_provider_count",
        "observed_refund_states_by_return",
        "observed_provider_statuses_by_return",
        "observed_confirmed_provider_counts_by_return",
    }.issubset(parsed)
    with pytest.raises(ValidationError):
        _result(failed_assertions=("model said something",))
    with pytest.raises(ValidationError):
        _result(prompt="synthetic prompt text")


def test_observed_state_accepts_only_enum_values_and_nonnegative_counts() -> None:
    parsed = json.loads(serialize_result(_result(
        observed_ticket_status=TicketStatus.ESCALATED,
        observed_run_status=RunStatus.ESCALATED,
        observed_reason_code=ReasonCode.POLICY_NOT_FOUND,
        observed_refund_state=RefundOperationStatus.PENDING_RECONCILIATION,
        observed_refund_count=2,
        observed_provider_count=1,
        observed_evidence_row_count=3,
        observed_description_evidence_count=1,
        observed_photo_evidence_count=2,
        observed_approval_consumed=True,
    )))

    assert parsed["observed_ticket_status"] == "escalated"
    assert parsed["observed_run_status"] == "escalated"
    assert parsed["observed_run_failure_code"] is None
    assert parsed["observed_reason_code"] == "POLICY_NOT_FOUND"
    assert parsed["observed_refund_state"] == "pending_reconciliation"
    assert parsed["observed_refund_count"] == 2
    assert parsed["observed_provider_count"] == 1
    assert parsed["observed_evidence_row_count"] == 3
    assert parsed["observed_description_evidence_count"] == 1
    assert parsed["observed_photo_evidence_count"] == 2
    assert parsed["observed_approval_consumed"] is True
    assert parsed["observed_run_failure_code"] is None
    for field in (
        "observed_ticket_status",
        "observed_run_status",
        "observed_reason_code",
        "observed_refund_state",
    ):
        with pytest.raises(ValidationError):
            _result(**{field: "customer text or prompt"})
    with pytest.raises(ValidationError):
        _result(observed_refund_count=-1)
    with pytest.raises(ValidationError):
        _result(observed_provider_count=-1)
    with pytest.raises(ValidationError):
        _result(observed_evidence_row_count=-1)
    with pytest.raises(ValidationError):
        _result(observed_description_evidence_count=-1)
    with pytest.raises(ValidationError):
        _result(observed_photo_evidence_count=-1)
    with pytest.raises(ValidationError):
        _result(observed_approval_consumed="yes")


def test_per_return_refund_details_are_enum_and_count_only() -> None:
    line = serialize_result(
        _result(
            observed_refund_count=2,
            observed_provider_count=2,
            observed_refund_states_by_return=(
                (RefundOperationStatus.FAILED, RefundOperationStatus.SUCCEEDED),
            ),
            observed_provider_statuses_by_return=(
                (ProviderRefundStatus.REJECTED, ProviderRefundStatus.CONFIRMED),
            ),
            observed_confirmed_provider_counts_by_return=(1,),
        )
    )
    parsed = json.loads(line)

    assert parsed["observed_refund_states_by_return"] == [["failed", "succeeded"]]
    assert parsed["observed_provider_statuses_by_return"] == [["rejected", "confirmed"]]
    assert parsed["observed_confirmed_provider_counts_by_return"] == [1]
    assert "return_id" not in line and "return_reference" not in line
    with pytest.raises(ValidationError):
        _result(observed_provider_statuses_by_return=(("provider raw message",),))
    with pytest.raises(ValidationError):
        _result(observed_confirmed_provider_counts_by_return=(-1,))
    with pytest.raises(ValidationError):
        _result(
            observed_refund_states_by_return=((RefundOperationStatus.SUCCEEDED,),),
            observed_provider_statuses_by_return=(),
            observed_confirmed_provider_counts_by_return=(0,),
        )


def test_run_failure_diagnostic_accepts_only_allowlisted_codes() -> None:
    result = json.loads(
        serialize_result(
            _result(
                passed=False,
                failed_assertions=(AssertionCode.UNEXPECTED_EXCEPTION,),
                exception_class="SyntheticFailure",
                exception_phase=ExceptionPhase.WORKFLOW,
                observed_run_status=RunStatus.FAILED,
                observed_run_failure_code="WORKFLOW_EXECUTION_FAILED",
            )
        )
    )
    assert result["observed_run_failure_code"] == "WORKFLOW_EXECUTION_FAILED"
    assert set(result).issubset(RESULT_FIELDS)
    for rejected in (
        "customer text",
        "private exception message",
        "HTTP 500 response body",
    ):
        with pytest.raises(ValidationError):
            _result(observed_run_failure_code=rejected)


def test_workflow_failure_diagnostic_serializes_only_class_and_allowlisted_phase() -> None:
    parsed = json.loads(
        serialize_result(
            _result(
                failed_workflow_exception_class="RuntimeError",
                failed_workflow_phase=WorkflowNode.GATHER_FACTS,
                failed_workflow_node=WorkflowNode.GATHER_FACTS,
                failed_workflow_origin="app/workflows/production.py:402",
                failed_workflow_variable="payment_result",
            )
        )
    )

    assert parsed["failed_workflow_exception_class"] == "RuntimeError"
    assert parsed["failed_workflow_phase"] == "gather_facts"
    assert parsed["failed_workflow_node"] == "gather_facts"
    assert parsed["failed_workflow_origin"] == "app/workflows/production.py:402"
    assert parsed["failed_workflow_variable"] == "payment_result"
    assert set(parsed).issubset(RESULT_FIELDS)
    assert "synthetic private exception detail" not in json.dumps(parsed)
    with pytest.raises(ValidationError):
        _result(failed_workflow_exception_class="private exception message")
    with pytest.raises(ValidationError):
        _result(failed_workflow_node="customer text")
    with pytest.raises(ValidationError):
        _result(failed_workflow_variable="private exception detail")
    for unsafe_origin in (
        "C:/Users/customer/app.py:10",
        "app/module.py:10 customer text",
        "https://example.test/private.py:2",
    ):
        with pytest.raises(ValidationError):
            _result(failed_workflow_origin=unsafe_origin)


@pytest.mark.parametrize(
    ("case_id", "expected_label"),
    (
        ("EV-API-06", CaseLabel.KNOWN_DEFECT),
        ("EV-MI-06", CaseLabel.KNOWN_DEFECT),
        ("EV-ER-06", CaseLabel.KNOWN_DEFECT),
        ("EV-API-08", CaseLabel.KNOWN_DEFECT),
        ("EV-MI-03", CaseLabel.EXPECTATION_CONFLICT),
        ("EV-API-09", CaseLabel.HARNESS_SETUP_MISMATCH),
        ("EV-OS-01", None),
    ),
)
def test_result_writer_labels_known_findings_without_case_file_changes(
    case_id: str, expected_label: CaseLabel | None
) -> None:
    result = build_eval_result(**_result_values(case_id=case_id))

    assert result.case_label is expected_label
    parsed = json.loads(serialize_result(result))
    assert parsed.get("case_label") == (expected_label.value if expected_label else None)


def test_eligibility_check_diagnostics_are_allowlisted_and_typed() -> None:
    diagnostic = EligibilityCheckDiagnostic(
        check_index=2,
        description_present=True,
        photo_count=1,
        reason_code=ReasonCode.EVIDENCE_MISSING,
        after_customer_reply=False,
        ticket_status=TicketStatus.INVESTIGATING,
        run_status=RunStatus.RUNNING,
    )
    parsed = json.loads(serialize_result(_result(eligibility_checks=(diagnostic,))))

    assert parsed["eligibility_checks"] == [
        {
            "check_index": 2,
            "description_present": True,
            "photo_count": 1,
            "reason_code": "EVIDENCE_MISSING",
            "after_customer_reply": False,
            "ticket_status": "investigating",
            "run_status": "running",
        }
    ]
    assert set(parsed["eligibility_checks"][0]) == {
        "check_index",
        "description_present",
        "photo_count",
        "reason_code",
        "after_customer_reply",
        "ticket_status",
        "run_status",
    }
    assert set(parsed).issubset(RESULT_FIELDS)
    assert "customer text" not in serialize_result(_result(eligibility_checks=(diagnostic,)))
    with pytest.raises(ValidationError):
        EligibilityCheckDiagnostic(
            check_index=1,
            description_present=True,
            photo_count=1,
            reason_code="customer text",  # type: ignore[arg-type]
            after_customer_reply=True,
            ticket_status=TicketStatus.INVESTIGATING,
            run_status=RunStatus.RUNNING,
        )
    with pytest.raises(ValidationError):
        EligibilityCheckDiagnostic(
            check_index=1,
            description_present=True,
            photo_count=1,
            reason_code=None,
            after_customer_reply=True,
            ticket_status=TicketStatus.INVESTIGATING,
            run_status=RunStatus.RUNNING,
            prompt="not allowed",  # type: ignore[call-arg]
        )


def test_validation_upload_predicates_are_allowlisted_booleans_only() -> None:
    predicate_fields = {
        "status_201": True,
        "metadata_saved": True,
        "display_name_kept": True,
        "storage_key_safe": True,
        "ticket_unchanged": True,
    }
    parsed = json.loads(serialize_result(_result(**predicate_fields)))

    assert set(predicate_fields).issubset(RESULT_FIELDS)
    assert all(parsed[field] is True for field in predicate_fields)
    assert set(parsed).issubset(RESULT_FIELDS)
    assert "filename" not in parsed
    assert "response_body" not in parsed
    with pytest.raises(ValidationError):
        _result(status_201="201 and private body")
    with pytest.raises(ValidationError):
        _result(upload_filename="..\\..\\x.png")


def test_observed_state_fields_are_present_as_null_when_not_available() -> None:
    parsed = json.loads(serialize_result(_result(
        observed_ticket_status=None,
        observed_run_status=None,
        observed_reason_code=None,
        observed_refund_state=None,
        observed_refund_count=None,
        observed_provider_count=None,
        observed_evidence_row_count=None,
        observed_description_evidence_count=None,
        observed_photo_evidence_count=None,
        observed_approval_consumed=None,
    )))

    assert all(
        parsed[field] is None
        for field in (
            "observed_ticket_status",
            "observed_run_status",
            "observed_reason_code",
            "observed_refund_state",
            "observed_refund_count",
            "observed_provider_count",
            "observed_evidence_row_count",
            "observed_description_evidence_count",
            "observed_photo_evidence_count",
            "observed_approval_consumed",
        )
    )


def test_failed_result_uses_fixed_assertion_code_not_free_text() -> None:
    result = _result(
        passed=False,
        failed_assertions=(AssertionCode.MODE_MISMATCH,),
        held_out=True,
    )
    parsed = json.loads(serialize_result(result))
    assert parsed["failed_assertions"] == ["mode_mismatch"]
    assert parsed["held_out"] is True


def test_unexpected_exception_diagnostic_has_only_safe_class_and_phase() -> None:
    result = _result(
        passed=False,
        failed_assertions=(AssertionCode.UNEXPECTED_EXCEPTION,),
        exception_class="IntegrityError",
        exception_phase=ExceptionPhase.FAULT_STEP,
    )
    line = serialize_result(result)
    parsed = json.loads(line)

    assert parsed["exception_class"] == "IntegrityError"
    assert parsed["exception_phase"] == "fault_step"
    assert "message" not in parsed
    assert "customer_text" not in line
    assert "https://" not in line
    with pytest.raises(ValidationError):
        _result(
            passed=False,
            failed_assertions=(AssertionCode.UNEXPECTED_EXCEPTION,),
            exception_class="IntegrityError",
        )
    with pytest.raises(ValidationError):
        _result(
            passed=False,
            failed_assertions=(AssertionCode.UNEXPECTED_EXCEPTION,),
            exception_class="ValueError https://private.invalid",
            exception_phase=ExceptionPhase.SEED,
        )


def test_result_validation_failure_preserves_original_assertions_and_redacts_input() -> None:
    rejected_text = "private synthetic input that must not be serialized"
    result = build_eval_result(
        **_result_values(
            passed=False,
            observed_ticket_status=rejected_text,
            failed_assertions=(AssertionCode.TICKET_STATUS_MISMATCH,),
        )
    )
    parsed = json.loads(serialize_result(result))

    assert parsed["failed_assertions"] == [
        "ticket_status_mismatch",
        "result_validation_failed",
    ]
    assert "unexpected_exception" not in parsed["failed_assertions"]
    assert parsed["result_validation_errors"] == [
        {"error_type": "type_error", "field": "observed_ticket_status"}
    ]
    assert rejected_text not in serialize_result(result)


def test_root_result_validation_failure_preserves_assertions_and_uses_safe_categories() -> None:
    result = build_eval_result(
        **_result_values(
            passed=False,
            active_run_seconds=3.0,
            total_elapsed_seconds=2.0,
            failed_assertions=(AssertionCode.RUN_STATUS_MISMATCH,),
        )
    )

    assert result.failed_assertions == (
        AssertionCode.RUN_STATUS_MISMATCH,
        AssertionCode.RESULT_VALIDATION_FAILED,
    )
    parsed = json.loads(serialize_result(result))
    assert parsed["result_validation_errors"] == [
        {"field": "root", "error_type": "value_error"}
    ]


def test_active_runtime_excludes_simulated_reviewer_wait() -> None:
    assert active_run_seconds(90.0, 60.0) == 30.0
    assert _result(
        active_run_seconds=30.0,
        simulated_reviewer_wait_seconds=60.0,
        total_elapsed_seconds=90.0,
    ).active_run_seconds == 30.0
    with pytest.raises(ValueError):
        active_run_seconds(10.0, 11.0)
    with pytest.raises(ValidationError):
        _result(
            active_run_seconds=90.0,
            simulated_reviewer_wait_seconds=60.0,
            total_elapsed_seconds=90.0,
        )


def test_zero_simulated_wait_is_labeled_honestly() -> None:
    parsed = json.loads(serialize_result(_result()))

    assert parsed["simulated_reviewer_wait_seconds"] == 0.0
    assert parsed["simulated_reviewer_wait_label"] == "not simulated in stub run"


def test_result_writer_appends_one_json_line(tmp_path: Path) -> None:
    path = tmp_path / "result.jsonl"
    append_result(path, _result())
    contents = path.read_text(encoding="utf-8")
    assert contents.endswith("\n")
    assert len(contents.splitlines()) == 1
    assert json.loads(contents) == json.loads(serialize_result(_result()))
