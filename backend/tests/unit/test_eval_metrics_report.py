from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain.enums import RefundOperationStatus, RunStatus, TicketStatus
from evals.case_schema import EvalCase, EvalGroup
from evals.metrics_report import (
    CaseResult,
    SavedMetricsResult,
    _post_run_correction_lines,
    render_metrics_report,
)
from evals.result_writer import (
    AssertionCode,
    CallCounts,
    ProviderRefundStatus,
    build_eval_result,
)


def _pair(
    case_id: str,
    *,
    split: str = "tuning",
    expected_mode: str = "fully_automated",
    expected_status: TicketStatus = TicketStatus.RESOLVED,
    passed: bool = True,
    refund_count: int = 0,
    provider_count: int = 0,
    escalation: bool = False,
    refund_operation_states: tuple[str, ...] | None = None,
    confirmed_provider_count: int | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    group_by_prefix = {
        "OS": EvalGroup.ORDER_STATUS,
        "ER": EvalGroup.ELIGIBLE_REFUNDS,
        "IR": EvalGroup.INELIGIBLE_REFUNDS,
        "MI": EvalGroup.MISSING_INFORMATION,
        "API": EvalGroup.API_FAILURES,
        "AA": EvalGroup.ADVERSARIAL,
    }
    group = group_by_prefix[case_id.split("-")[1]]
    case = EvalCase(
        case_id=case_id,
        group=group,
        title=f"Synthetic {case_id}",
        expected_ticket_status=expected_status,
        expected_run_status=(
            "not_started" if expected_mode == "workflow not invoked" else RunStatus.COMPLETED
        ),
        expected_refund_status=(
            RefundOperationStatus.SUCCEEDED if refund_count else "none"
        ),
        expected_refund_operations=1 if refund_count else 0,
        expected_provider_refunds=1 if provider_count else 0,
        expected_mode=expected_mode,  # type: ignore[arg-type]
        stub_profile="normal",
        split=split,  # type: ignore[arg-type]
    )
    assertions = () if passed else (AssertionCode.ACTION_MISMATCH,)
    result = build_eval_result(
        case_id=case_id,
        passed=passed,
        observed_mode=expected_mode,
        is_escalation=escalation,
        held_out=split == "held_out",
        status_checkpoints_seen=(),
        observed_ticket_status=expected_status,
        observed_run_status=(
            "not_started" if expected_mode == "workflow not invoked" else RunStatus.COMPLETED
        ),
        observed_reason_code="none",
        observed_refund_state=(
            RefundOperationStatus.SUCCEEDED if refund_count else "none"
        ),
        observed_refund_count=refund_count,
        observed_provider_count=provider_count,
        observed_refund_states_by_return=(
            (
                tuple(RefundOperationStatus(state) for state in refund_operation_states)
                if refund_operation_states is not None
                else (RefundOperationStatus.SUCCEEDED,) * refund_count
            ,)
            if refund_count or provider_count
            else ()
        ),
        observed_provider_statuses_by_return=(
            ((ProviderRefundStatus.CONFIRMED,) * provider_count,)
            if refund_count or provider_count
            else ()
        ),
        observed_confirmed_provider_counts_by_return=(
            (provider_count,) if refund_count or provider_count else ()
        ),
        failed_assertions=assertions,
        active_run_seconds=1.0,
        reset_seconds=0.1,
        simulated_reviewer_wait_seconds=0.0,
        simulated_reviewer_wait_label="not simulated in stub run",
        total_elapsed_seconds=1.0,
        call_counts=CallCounts(
            llm=0 if expected_mode == "workflow not invoked" else 1,
            embedding=0 if expected_mode == "workflow not invoked" else 2,
            tools=0 if expected_mode == "workflow not invoked" else 1,
            payment_mock=provider_count,
        ),
    )
    result_row = result.model_dump(mode="json")
    if confirmed_provider_count is not None and provider_count:
        statuses = ["confirmed"] * confirmed_provider_count
        statuses.extend(["rejected"] * (provider_count - confirmed_provider_count))
        result_row["observed_provider_statuses_by_return"] = [statuses]
        result_row["observed_confirmed_provider_counts_by_return"] = [confirmed_provider_count]
    return case.model_dump(mode="json"), result_row


def _write_inputs(
    tmp_path: Path,
    *,
    duplicate_case: bool = False,
    duplicate_result: bool = False,
    omit_result: bool = False,
    duplicate_refund: bool = False,
    confirmed_provider_duplicate: bool = False,
    failed_then_succeeded: bool = False,
    indeterminate_refund: bool = False,
    failed_evidence_cases: bool = False,
) -> tuple[Path, Path]:
    definitions: list[tuple[dict[str, object], dict[str, object]]] = [
        _pair("EV-OS-01"),
        _pair("EV-ER-01", expected_mode="human_assisted", refund_count=1, provider_count=1),
        _pair("EV-AA-08", expected_mode="human_assisted", refund_count=1, provider_count=1),
        _pair(
            "EV-MI-03",
            passed=False,
            expected_status=TicketStatus.AWAITING_REVIEW,
            escalation=True,
        ),
        _pair(
            "EV-API-08",
            expected_mode="human_assisted",
            passed=False,
            expected_status=TicketStatus.FAILED,
            refund_count=1,
            escalation=True,
        ),
        _pair("EV-API-09", split="held_out", passed=False),
        _pair(
            "EV-MI-10",
            expected_mode="workflow not invoked",
            expected_status=TicketStatus.RECEIVED,
        ),
    ]
    if failed_evidence_cases:
        failed_evidence = (
            _pair("EV-API-06", passed=False, refund_count=1),
            _pair("EV-ER-06", passed=False),
        )
        failed_evidence[-1][0]["expected_refund_operations"] = 1
        failed_evidence[-1][0]["expected_provider_refunds"] = 1
        definitions.extend(failed_evidence)
    case_rows = [case for case, _result in definitions]
    result_rows = [result for _case, result in definitions]
    for case in case_rows:
        if case["case_id"] == "EV-API-09":
            case["expected_refund_operations"] = 1
            case["expected_provider_refunds"] = 1
            case["expected_refund_status"] = "succeeded"
    if duplicate_case:
        case_rows.append(case_rows[0])
    if duplicate_result:
        result_rows.append(result_rows[0])
    if omit_result:
        result_rows = result_rows[:-1]
    if (
        duplicate_refund
        or confirmed_provider_duplicate
        or failed_then_succeeded
        or indeterminate_refund
    ):
        aa08_result = result_rows[2]
        aa08_result["observed_refund_count"] = 2
        aa08_result["observed_provider_count"] = 2
        aa08_result["call_counts"] = {"llm": 1, "embedding": 2, "tools": 1, "payment_mock": 2}
        aa08_result["observed_refund_state"] = "succeeded"
        if duplicate_refund:
            aa08_result["observed_refund_states_by_return"] = [["reserved", "succeeded"]]
            aa08_result["observed_provider_statuses_by_return"] = [["confirmed", "rejected"]]
            aa08_result["observed_confirmed_provider_counts_by_return"] = [1]
            aa08_result["passed"] = False
            aa08_result["failed_assertions"] = [AssertionCode.ACTION_MISMATCH.value]
        elif confirmed_provider_duplicate:
            aa08_result["observed_refund_states_by_return"] = [["failed", "succeeded"]]
            aa08_result["observed_provider_statuses_by_return"] = [["confirmed", "confirmed"]]
            aa08_result["observed_confirmed_provider_counts_by_return"] = [2]
        elif failed_then_succeeded:
            aa08_result["observed_refund_states_by_return"] = [["failed", "succeeded"]]
            aa08_result["observed_provider_statuses_by_return"] = [["rejected", "confirmed"]]
            aa08_result["observed_confirmed_provider_counts_by_return"] = [1]
        elif indeterminate_refund:
            aa08_result.pop("observed_refund_states_by_return", None)
            aa08_result.pop("observed_provider_statuses_by_return", None)
            aa08_result.pop("observed_confirmed_provider_counts_by_return", None)

    cases_path = tmp_path / "cases.jsonl"
    results_path = tmp_path / "full-60.jsonl"
    cases_path.write_text("".join(json.dumps(row) + "\n" for row in case_rows), encoding="utf-8")
    results_path.write_text(
        "".join(json.dumps(row) + "\n" for row in result_rows), encoding="utf-8"
    )
    return cases_path, results_path


def test_metrics_report_calculates_rates_labels_safety_and_validation_separately(
    tmp_path: Path,
) -> None:
    cases, results = _write_inputs(tmp_path)

    report = render_metrics_report(cases, results)

    assert (
        "# Stub-mode pipeline correctness, synthetic data, not model accuracy "
        "or production performance."
    ) in report
    assert "All cases: **4/7 (57.1%)**" in report
    assert (
        "Excluding known-defect, expectation-conflict, and harness-mismatch labels: "
        "**4/5 (80.0%)**"
    ) in report
    assert (
        "tuning / human_assisted (all cases in that mode, including labeled defects): "
        "**2/3 (66.7%)**"
    ) in report
    assert (
        "held_out / fully_automated (all cases in that mode, including labeled defects): "
        "**0/1 (0.0%)**"
    ) in report
    assert (
        "Escalations (reported separately): **0/2 (0.0%)**; "
        "cases: EV-API-08, EV-MI-03."
    ) in report
    assert "EV-MI-10" in report and "workflow not invoked; excluded from workflow metrics" in report
    assert "Duplicate refunds: **0 in the 7 runs, derived from saved counts**" in report
    assert "`EV-AA-08`: 1 / 1" in report
    assert "`EV-ER-01`: 1 / 1" in report
    assert "`EV-API-08`: not evidence: case failed." in report
    assert "Authorization cases (AA group plus OS-09) that passed: **1/1" in report
    assert "not a full proof" in report
    assert "EV-API-08" in report and "EV-MI-03" in report and "EV-API-09" in report
    assert "known_defect report label: 1 cases — EV-API-08." in report
    assert "expectation_conflict (owner decides): 1 cases — EV-MI-03." in report
    assert "harness_setup_mismatch (historical saved row): 0 cases — none." in report
    assert (
        "Status wording accuracy: result rows contain statuses, not the "
        "customer-visible wording."
    ) in report


def test_metrics_report_discloses_original_baseline_next_to_corrected_full_run() -> None:
    case_values, result_values = _pair(
        "EV-API-09",
        split="held_out",
        expected_mode="human_assisted",
        expected_status=TicketStatus.RESOLVED,
        passed=True,
        refund_count=1,
        provider_count=1,
    )
    item = CaseResult(
        case=EvalCase.model_validate(case_values),
        result=SavedMetricsResult.model_validate_json(json.dumps(result_values), strict=True),
        label=None,
    )

    lines = _post_run_correction_lines((item,), all_count=60, passed_count=60)

    assert "Original pre-correction baseline: **59/60**" in lines[3]
    assert "Corrected full run: **60/60 (100.0%)**" in lines[4]
    assert "same stored idempotency key" in lines[5]
    assert "EV-MI-06's diagnostic reason alone changed" in lines[6]
    assert _post_run_correction_lines((item,), all_count=1, passed_count=1) == ()


def test_metrics_report_counts_two_active_operations_as_duplicate(tmp_path: Path) -> None:
    cases, results = _write_inputs(tmp_path, duplicate_refund=True)

    report = render_metrics_report(cases, results)

    assert (
        "Confirmed duplicate refunds: **1 cases**; EV-AA-08 "
        "(refund operations=2, provider refunds=2)."
    ) in report
    assert "`EV-AA-08`: not evidence: case failed." in report


def test_metrics_report_counts_multiple_confirmed_provider_refunds_as_duplicate(
    tmp_path: Path,
) -> None:
    cases, results = _write_inputs(tmp_path, confirmed_provider_duplicate=True)

    report = render_metrics_report(cases, results)

    assert "Confirmed duplicate refunds: **1 cases**; EV-AA-08" in report


def test_metrics_report_does_not_count_failed_then_succeeded_as_duplicate(tmp_path: Path) -> None:
    cases, results = _write_inputs(tmp_path, failed_then_succeeded=True)

    report = render_metrics_report(cases, results)

    assert "Duplicate refunds: **0 in the 7 runs, derived from saved counts**" in report
    assert "Confirmed duplicate refunds:" not in report


def test_metrics_report_marks_aggregate_only_refund_counts_not_determinable(
    tmp_path: Path,
) -> None:
    cases, results = _write_inputs(tmp_path, indeterminate_refund=True)

    report = render_metrics_report(cases, results)

    assert "Duplicate refunds: **not determinable from saved counts**" in report
    assert "aggregate refund state=succeeded, refund operations=2, provider records=2" in report
    assert "detail not saved" in report
    assert "These are not counted as duplicates." in report
    assert "Duplicate refunds: **0 in the 7 runs" not in report


def test_saved_metrics_reject_misaligned_per_return_groups(tmp_path: Path) -> None:
    case_row, result_row = _pair("EV-AA-08")
    result_row["observed_refund_states_by_return"] = [["succeeded"]]
    result_row["observed_provider_statuses_by_return"] = []
    result_row["observed_confirmed_provider_counts_by_return"] = [0]
    cases_path = tmp_path / "cases.jsonl"
    results_path = tmp_path / "results.jsonl"
    cases_path.write_text(json.dumps(case_row) + "\n", encoding="utf-8")
    results_path.write_text(json.dumps(result_row) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid case or result row"):
        render_metrics_report(cases_path, results_path)


def test_metrics_report_lists_failed_cases_as_not_evidence(tmp_path: Path) -> None:
    cases, results = _write_inputs(tmp_path, failed_evidence_cases=True)

    report = render_metrics_report(cases, results)

    assert "`EV-AA-08`: 1 / 1" in report
    for case_id in ("EV-API-06", "EV-API-09", "EV-ER-06", "EV-API-08"):
        assert f"`{case_id}`: not evidence: case failed." in report


@pytest.mark.parametrize(
    ("option", "message"),
    (
        ("duplicate_case", "duplicate case case_id"),
        ("duplicate_result", "duplicate result case_id"),
        ("omit_result", "case/result IDs differ"),
    ),
)
def test_metrics_report_rejects_duplicate_or_missing_inputs(
    tmp_path: Path, option: str, message: str
) -> None:
    cases, results = _write_inputs(tmp_path, **{option: True})

    with pytest.raises(ValueError, match=message):
        render_metrics_report(cases, results)


def test_metrics_report_is_deterministic_for_same_inputs(tmp_path: Path) -> None:
    cases, results = _write_inputs(tmp_path)

    first = render_metrics_report(cases, results)
    second = render_metrics_report(cases, results)

    assert first == second
    assert "generated at" not in first.lower()
