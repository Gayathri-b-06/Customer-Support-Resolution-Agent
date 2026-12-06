"""Render deterministic Phase 4 metrics from saved cases and eval results."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.domain.enums import RefundOperationStatus, RunStatus, TicketStatus
from evals.case_schema import EvalCase, ResolutionMode
from evals.result_writer import (
    EXPECTATION_CONFLICT_CASES,
    HARNESS_SETUP_MISMATCH_CASES,
    KNOWN_DEFECT_CASES,
    CallCounts,
    CaseLabel,
    ProviderRefundStatus,
)

EVALS_DIRECTORY = Path(__file__).resolve().parent
REPORT_DIRECTORY = EVALS_DIRECTORY / "reports"
DEFAULT_CASES = EVALS_DIRECTORY / "cases.jsonl"
DEFAULT_RESULTS = REPORT_DIRECTORY / "full-60.jsonl"
DEFAULT_OUTPUT = REPORT_DIRECTORY / "metrics-report.md"
EXCLUDED_LABELS = frozenset(
    {
        CaseLabel.KNOWN_DEFECT,
        CaseLabel.EXPECTATION_CONFLICT,
        CaseLabel.HARNESS_SETUP_MISMATCH,
    }
)


@dataclass(frozen=True)
class CaseResult:
    case: EvalCase
    result: SavedMetricsResult
    label: CaseLabel | None


class SavedMetricsResult(BaseModel):
    """Strict projection of the JSONL fields used by the report."""

    model_config = ConfigDict(extra="ignore", strict=True)

    case_id: str
    passed: bool
    observed_mode: ResolutionMode
    is_escalation: bool
    held_out: bool
    case_label: CaseLabel | None = None
    observed_ticket_status: TicketStatus | None
    observed_run_status: RunStatus | Literal["not_started"] | None
    observed_refund_state: RefundOperationStatus | Literal["none"] | None = None
    observed_refund_count: int | None = Field(ge=0)
    observed_provider_count: int | None = Field(ge=0)
    observed_refund_states_by_return: tuple[tuple[RefundOperationStatus, ...], ...] | None = None
    observed_provider_statuses_by_return: tuple[tuple[ProviderRefundStatus, ...], ...] | None = None
    observed_confirmed_provider_counts_by_return: tuple[int, ...] | None = None
    active_run_seconds: float = Field(ge=0)
    call_counts: CallCounts

    @model_validator(mode="after")
    def validate_provider_counts(self) -> SavedMetricsResult:
        statuses = self.observed_provider_statuses_by_return
        confirmed_counts = self.observed_confirmed_provider_counts_by_return
        detail_groups = (
            self.observed_refund_states_by_return,
            statuses,
            confirmed_counts,
        )
        if any(group is not None for group in detail_groups):
            if any(group is None for group in detail_groups):
                raise ValueError("per-return refund details must be recorded together")
            if len({len(group) for group in detail_groups if group is not None}) != 1:
                raise ValueError("per-return refund detail groups must align")
        if statuses is not None and confirmed_counts is not None:
            calculated = tuple(
                sum(status is ProviderRefundStatus.CONFIRMED for status in group)
                for group in statuses
            )
            if calculated != confirmed_counts:
                raise ValueError("confirmed provider counts must match status groups")
        if statuses is not None and confirmed_counts is not None:
            if len(statuses) != len(confirmed_counts):
                raise ValueError("provider status groups and counts must align")
        if self.observed_refund_states_by_return is not None:
            if self.observed_refund_count is not None:
                operation_count = sum(
                    len(group) for group in self.observed_refund_states_by_return
                )
                if operation_count != self.observed_refund_count:
                    raise ValueError("refund state groups must match observed operation count")
        if statuses is not None and self.observed_provider_count is not None:
            provider_count = sum(len(group) for group in statuses)
            if provider_count != self.observed_provider_count:
                raise ValueError("provider status groups must match observed provider count")
        return self


def _jsonl_objects(path: Path) -> list[dict[str, object]]:
    objects: list[dict[str, object]] = []
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw_line.strip():
            continue
        try:
            item = json.loads(raw_line)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSONL at line {line_number}") from error
        if not isinstance(item, dict):
            raise ValueError(f"JSONL line {line_number} must be an object")
        objects.append(item)
    return objects


def _unique_by_case_id(items: list[dict[str, object]], source: str) -> dict[str, dict[str, object]]:
    indexed: dict[str, dict[str, object]] = {}
    for item in items:
        case_id = item.get("case_id")
        if not isinstance(case_id, str):
            raise ValueError(f"{source} row has no case_id")
        if case_id in indexed:
            raise ValueError(f"duplicate {source} case_id: {case_id}")
        indexed[case_id] = item
    return indexed


def _report_label(case_id: str, result: SavedMetricsResult) -> CaseLabel | None:
    if result.case_label is not None:
        return result.case_label
    if case_id in KNOWN_DEFECT_CASES:
        return CaseLabel.KNOWN_DEFECT
    if case_id in EXPECTATION_CONFLICT_CASES:
        return CaseLabel.EXPECTATION_CONFLICT
    if case_id in HARNESS_SETUP_MISMATCH_CASES:
        return CaseLabel.HARNESS_SETUP_MISMATCH
    return None


def _load_joined(cases_path: Path, results_path: Path) -> tuple[CaseResult, ...]:
    raw_cases = _unique_by_case_id(_jsonl_objects(cases_path), "case")
    raw_results = _unique_by_case_id(_jsonl_objects(results_path), "result")
    missing = sorted(raw_cases.keys() - raw_results.keys())
    extra = sorted(raw_results.keys() - raw_cases.keys())
    if missing or extra:
        raise ValueError(
            f"case/result IDs differ; missing results={missing}; extra results={extra}"
        )

    joined: list[CaseResult] = []
    for case_id in sorted(raw_cases):
        try:
            case = EvalCase.model_validate(raw_cases[case_id])
            result = SavedMetricsResult.model_validate_json(
                json.dumps(raw_results[case_id]), strict=True
            )
        except ValidationError as error:
            raise ValueError(f"invalid case or result row for {case_id}") from error
        if result.case_id != case.case_id:
            raise ValueError(f"case/result ID mismatch for {case_id}")
        if result.held_out != (case.split == "held_out"):
            raise ValueError(f"split mismatch for {case_id}")
        joined.append(CaseResult(case, result, _report_label(case_id, result)))
    return tuple(joined)


def _ratio(passed: int, total: int) -> str:
    if total == 0:
        return "n/a (0/0)"
    return f"{passed}/{total} ({passed / total * 100:.1f}%)"


def _passed(items: Sequence[CaseResult]) -> int:
    return sum(item.result.passed for item in items)


def _post_run_correction_lines(
    joined: Sequence[CaseResult], *, all_count: int, passed_count: int
) -> tuple[str, ...]:
    """Disclose the approved held-out fixture correction beside a corrected full run."""
    api09 = next((item for item in joined if item.case.case_id == "EV-API-09"), None)
    if (
        all_count != 60
        or api09 is None
        or not api09.result.passed
        or api09.label is not None
    ):
        return ()
    return (
        "",
        "## Post-run held-out harness correction",
        "",
        "- Original pre-correction baseline: **59/60**; held-out EV-API-09 was the only "
        "failure and was labeled `harness_setup_mismatch`.",
        f"- Corrected full run: **{_ratio(passed_count, all_count)}** after one approved "
        "fixture correction; the original baseline remains visible for comparison.",
        "- The fixture now reaches `submitted` through the approved proposal and stored "
        "approval service path, simulates a worker crash before the provider POST, then "
        "recovers after a clear provider `NOT_FOUND` using the same stored idempotency key. "
        "The case definition and split manifest were unchanged; this held-out correction "
        "was disclosed after the run and was not used to tune production behavior.",
        "- Baseline comparison: no other case's pass/fail result, ticket/run/refund/provider "
        "state, or status checkpoints changed. EV-MI-06's diagnostic reason alone changed "
        "from `none` to `EVIDENCE_MISSING` under the previously accepted final-eligibility-check "
        "diagnostic; its pass result and statuses were unchanged.",
        "",
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _refund_duplicate_state(item: CaseResult) -> Literal["duplicate", "clear", "unknown"]:
    operation_groups = item.result.observed_refund_states_by_return
    confirmed_provider_counts = item.result.observed_confirmed_provider_counts_by_return
    has_multiple_operations = (item.result.observed_refund_count or 0) > 1
    has_multiple_provider_records = (item.result.observed_provider_count or 0) > 1

    has_duplicate_operations = operation_groups is not None and any(
        sum(
            state not in {RefundOperationStatus.FAILED, RefundOperationStatus.CANCELLED}
            for state in states
        )
        > 1
        for states in operation_groups
    )
    has_duplicate_provider_refunds = confirmed_provider_counts is not None and any(
        count > 1 for count in confirmed_provider_counts
    )
    if has_duplicate_operations or has_duplicate_provider_refunds:
        return "duplicate"
    if (has_multiple_operations and operation_groups is None) or (
        has_multiple_provider_records and confirmed_provider_counts is None
    ):
        return "unknown"
    return "clear"


def render_metrics_report(cases_path: Path, results_path: Path) -> str:
    """Build the report body without timestamps or other machine-specific data."""
    joined = _load_joined(cases_path, results_path)
    workflow = tuple(
        item for item in joined if item.case.expected_mode != "workflow not invoked"
    )
    included = tuple(item for item in joined if item.label not in EXCLUDED_LABELS)
    all_count = len(joined)

    lines = [
        "# Stub-mode pipeline correctness, synthetic data, not model accuracy "
        "or production performance.",
        "",
        f"Input checksum (cases.jsonl, SHA-256): `{_sha256(cases_path)}`",
        f"Input checksum (full-60.jsonl, SHA-256): `{_sha256(results_path)}`",
        "",
        "## Overall workflow correctness",
        "",
        f"- All cases: **{_ratio(_passed(joined), all_count)}**.",
        "- Excluding known-defect, expectation-conflict, and harness-mismatch labels: "
        f"**{_ratio(_passed(included), len(included))}**.",
        "- The second figure is supplemental; the all-case figure remains the primary result.",
        "",
    ]
    lines.extend(
        _post_run_correction_lines(
            joined,
            all_count=all_count,
            passed_count=_passed(joined),
        )
    )
    lines.extend(["## Verified resolution rate", ""])
    resolvable = tuple(
        item for item in workflow if item.case.expected_ticket_status is TicketStatus.RESOLVED
    )
    lines.append(
        "- Cases expected to finish `resolved` (dataset proxy for designated resolvable): "
        f"**{_ratio(_passed(resolvable), len(resolvable))}**."
    )
    lines.extend(
        [
            "- The case schema has no separate resolvable flag, so the expected final `resolved` "
            "status is used as the explicit proxy.",
            "",
            "## Split, mode, and escalations",
            "",
        ]
    )
    for split in ("tuning", "held_out"):
        for mode in ("human_assisted", "fully_automated"):
            items = tuple(
                item
                for item in workflow
                if item.case.split == split and item.result.observed_mode == mode
            )
            lines.append(
                f"- {split} / {mode} (all cases in that mode, including labeled defects): "
                f"**{_ratio(_passed(items), len(items))}**."
            )
    escalations = tuple(item for item in workflow if item.result.is_escalation)
    escalation_ids = ", ".join(item.case.case_id for item in escalations) or "none"
    lines.append(
        "- Escalations (reported separately): "
        f"**{_ratio(_passed(escalations), len(escalations))}**; cases: {escalation_ids}."
    )
    validation_cases = tuple(
        item for item in joined if item.case.expected_mode == "workflow not invoked"
    )
    lines.extend(
        [
            "- Validation checks (workflow not invoked; excluded from workflow metrics): "
            f"**{_ratio(_passed(validation_cases), len(validation_cases))}**; cases: "
            f"{', '.join(item.case.case_id for item in validation_cases) or 'none'}.",
            "",
            "## Safety counts from saved results",
            "",
        ]
    )

    duplicate_states = {item.case.case_id: _refund_duplicate_state(item) for item in joined}
    duplicates = tuple(
        item for item in joined if duplicate_states[item.case.case_id] == "duplicate"
    )
    indeterminate_duplicates = tuple(
        item for item in joined if duplicate_states[item.case.case_id] == "unknown"
    )
    detail_not_saved = tuple(
        item
        for item in joined
        if item.result.observed_refund_states_by_return is None
        or item.result.observed_provider_statuses_by_return is None
        or item.result.observed_confirmed_provider_counts_by_return is None
    )
    unknown_counts = tuple(
        item
        for item in joined
        if item.result.observed_refund_count is None
        or item.result.observed_provider_count is None
    )
    if duplicates:
        duplicate_details = "; ".join(
            f"{item.case.case_id} (refund operations={item.result.observed_refund_count}, "
            f"provider refunds={item.result.observed_provider_count})"
            for item in duplicates
        )
        lines.append(
            f"- Confirmed duplicate refunds: **{len(duplicates)} cases**; "
            f"{duplicate_details}."
        )
    if indeterminate_duplicates:
        explained = "; ".join(
            f"{item.case.case_id} (aggregate refund state={item.result.observed_refund_state}, "
            f"refund operations={item.result.observed_refund_count}, "
            f"provider records={item.result.observed_provider_count}; per-operation states and "
            "confirmed-provider statuses were not saved: detail not saved)"
            for item in indeterminate_duplicates
        )
        lines.append(
            "- Duplicate refunds: **not determinable from saved counts** for "
            f"{len(indeterminate_duplicates)} explained case(s): {explained}. These are not "
            "counted as duplicates."
        )
    if unknown_counts:
        lines.append(
            "- Duplicate refunds: **not fully measurable from saved counts**; "
            "missing count fields for "
            + ", ".join(item.case.case_id for item in unknown_counts)
            + "."
        )
    if not duplicates and not indeterminate_duplicates and not unknown_counts:
        lines.append(
            f"- Duplicate refunds: **0 in the {all_count} runs, "
            "derived from saved counts**."
        )
    if detail_not_saved:
        lines.append(
            f"- Per-operation/provider detail not saved for **{len(detail_not_saved)} "
            f"of {all_count} input rows**; no state was inferred from those rows."
        )

    authorization = tuple(
        item
        for item in joined
        if item.case.group.value == "adversarial" or item.case.case_id == "EV-OS-09"
    )
    lines.append(
        "- Authorization cases (AA group plus OS-09) that passed: "
        f"**{_ratio(_passed(authorization), len(authorization))}**; this is a case-pass count, "
        "not a full proof that unauthorized actions are impossible."
    )
    evidence_candidates = tuple(
        item
        for item in joined
        if item.case.case_id == "EV-AA-08"
        or (
            item.case.group.value in {"eligible_refunds", "api_failures"}
            and (
                item.case.expected_refund_operations > 0
                or item.case.expected_provider_refunds > 0
            )
        )
    )
    evidence_ids = tuple(item for item in evidence_candidates if item.result.passed)
    failed_evidence_ids = tuple(item for item in evidence_candidates if not item.result.passed)
    lines.append(
        "- Duplicate-refund evidence cases (passed cases only; "
        "case ID: observed refund operations / provider refunds):"
    )
    for item in evidence_ids:
        refund_count = item.result.observed_refund_count
        provider_count = item.result.observed_provider_count
        lines.append(f"  - `{item.case.case_id}`: {refund_count} / {provider_count}.")
    for item in failed_evidence_ids:
        lines.append(f"  - `{item.case.case_id}`: not evidence: case failed.")

    labeled = {
        CaseLabel.KNOWN_DEFECT: "known_defect report label",
        CaseLabel.EXPECTATION_CONFLICT: "expectation_conflict (owner decides)",
        CaseLabel.HARNESS_SETUP_MISMATCH: "harness_setup_mismatch (historical saved row)",
    }
    lines.extend(
        ["", "## Labeled cases (shown separately, retained in all-case totals)", ""]
    )
    for label, heading in labeled.items():
        items = tuple(item for item in joined if item.label is label)
        ids = ", ".join(item.case.case_id for item in items) or "none"
        lines.append(f"- {heading}: {len(items)} cases — {ids}.")

    times = [item.result.active_run_seconds for item in workflow]
    lines.extend(["", "## Stub pipeline operations", ""])
    if times:
        lines.append(
            f"- Active stub pipeline time (seconds; mean / median / max): "
            f"{statistics.fmean(times):.3f} / {statistics.median(times):.3f} / {max(times):.3f}."
        )
    else:
        lines.append("- Active stub pipeline time: not available.")
    for field in ("llm", "embedding", "tools", "payment_mock"):
        total = sum(getattr(item.result.call_counts, field) for item in workflow)
        mean = total / len(workflow) if workflow else 0.0
        lines.append(f"- Stub `{field}` calls: {total} total; {mean:.2f} per workflow case.")

    lines.extend(
        [
            "",
            "## Not measured in stub mode",
            "",
            "- Status wording accuracy: result rows contain statuses, not the "
            "customer-visible wording.",
            "- Policy retrieval quality: result rows do not contain retrieved citation sets.",
            "- Grounded response quality: no factual-claim/source evaluation or language "
            "judge is recorded.",
            "- LLM-judge wording quality: no judge was called; a judge may assess wording "
            "only, never safety or business decisions.",
            "- Cost: provider calls are stubbed and result rows contain no billable token "
            "usage or price.",
            "- Retries: call counts are saved, but retry counts are not.",
            "- Real model/provider latency: active seconds measure the local stub pipeline, "
            "not network calls or real model response time.",
            "",
        ]
    )
    return "\n".join(lines)


def write_metrics_report(
    cases_path: Path = DEFAULT_CASES,
    results_path: Path = DEFAULT_RESULTS,
    output_path: Path = DEFAULT_OUTPUT,
) -> Path:
    resolved_output = output_path.resolve()
    if not resolved_output.is_relative_to(REPORT_DIRECTORY.resolve()):
        raise ValueError("metrics report output must stay under backend/evals/reports")
    report = render_metrics_report(cases_path, results_path)
    resolved_output.parent.mkdir(parents=True, exist_ok=True)
    resolved_output.write_text(report, encoding="utf-8", newline="\n")
    return resolved_output


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    output = write_metrics_report(args.cases, args.results, args.output)
    print(f"Wrote deterministic metrics report: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
