"""Guarded full-dataset pipeline-correctness run; never uses dotenv settings."""

from __future__ import annotations

import json
import os
from collections import Counter

import pytest

from app.domain.enums import RefundOperationStatus, RunStatus, TicketStatus
from evals.case_schema import EvalGroup
from evals.run_evals import FULL_REPORT_PATH, REPORT_DIRECTORY, run_cases, select_cases
from evals.stub_profiles import load_case_profiles

pytestmark = pytest.mark.integration


@pytest.mark.eval_full
def test_api09_submitted_not_found_recovery_uses_the_stored_key_once() -> None:
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("Set TEST_DATABASE_URL to the guarded local test database for this test")

    selected = select_cases(load_case_profiles(), selection="case", value="EV-API-09")
    output_path = REPORT_DIRECTORY / "api09-single-check.jsonl"
    results = run_cases(selected, output_path)

    assert len(results) == 1
    result = results[0]
    assert result.case_id == "EV-API-09"
    assert result.passed, tuple(code.value for code in result.failed_assertions)
    assert result.observed_ticket_status is TicketStatus.RESOLVED
    assert result.observed_run_status is RunStatus.COMPLETED
    assert result.observed_refund_state is RefundOperationStatus.SUCCEEDED
    assert result.observed_refund_count == 1
    assert result.observed_provider_count == 1
    assert result.status_checkpoints_seen == (
        TicketStatus.INVESTIGATING,
        TicketStatus.AWAITING_REVIEW,
        TicketStatus.PROCESSING,
        TicketStatus.RESOLVED,
    )


@pytest.mark.eval_full
def test_all_cases_run_in_split_order_and_report_failures_without_stopping() -> None:
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("Set TEST_DATABASE_URL to the guarded local test database for this test")

    selected = select_cases(load_case_profiles(), selection="all")
    results = run_cases(selected, FULL_REPORT_PATH)

    assert len(results) == 60
    assert sum(result.held_out for result in results) == 12
    assert tuple(result.held_out for result in results) == (False,) * 48 + (True,) * 12
    held_out_by_group = Counter(
        case.group.value
        for case, _profile in selected
        if case.split == "held_out"
    )
    assert held_out_by_group == Counter({group.value: 2 for group in EvalGroup})

    known_failures: set[str] = set()
    failed = {
        result.case_id: tuple(code.value for code in result.failed_assertions)
        for result in results
        if not result.passed
    }
    assert set(failed) == known_failures, (
        f"Expected only the known failures {sorted(known_failures)}; "
        f"observed {failed}"
    )

    lines = FULL_REPORT_PATH.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 60
    records = tuple(json.loads(line) for line in lines)
    assert tuple(record["case_id"] for record in records) == tuple(
        case.case_id for case, _profile in selected
    )
    assert all(record["held_out"] for record in records[-12:])
    assert all(not record["held_out"] for record in records[:48])
    assert all(
        record["simulated_reviewer_wait_seconds"] == 0.0
        and record["simulated_reviewer_wait_label"] == "not simulated in stub run"
        for record in records
    )
    assert all("customer_text" not in line and "prompt" not in line for line in lines)
