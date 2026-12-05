"""Validation-only checks for the committed synthetic P4-1 dataset."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from evals.case_schema import EvalCase, EvalGroup, expected_group_for_id

EVALS_DIR = Path(__file__).parents[2] / "evals"
CASES_PATH = EVALS_DIR / "cases.jsonl"
MANIFEST_PATH = EVALS_DIR / "split_manifest.json"
EXPECTED_GROUP_COUNTS = {group.value: 10 for group in EvalGroup}
SENSITIVE_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|password|secret|bearer)\s*[:=]"),
    re.compile(r"(?i)https?://[^\s]+"),
    re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE),
)


def _load_raw_cases() -> tuple[list[dict[str, Any]], bytes]:
    content = CASES_PATH.read_bytes()
    rows = [json.loads(line) for line in content.decode("utf-8").splitlines() if line]
    return rows, content


def _load_cases() -> tuple[list[EvalCase], list[dict[str, Any]], bytes]:
    raw_cases, content = _load_raw_cases()
    return [EvalCase.model_validate(row) for row in raw_cases], raw_cases, content


def test_all_jsonl_rows_match_the_frozen_case_schema() -> None:
    cases, _, _ = _load_cases()
    assert len(cases) == 60


def test_ids_are_unique_and_match_their_group_prefix() -> None:
    cases, _, _ = _load_cases()
    ids = [case.case_id for case in cases]
    assert len(ids) == len(set(ids))
    assert all(case.group is expected_group_for_id(case.case_id) for case in cases)


def test_each_group_has_ten_cases_and_exactly_two_held_out() -> None:
    cases, _, _ = _load_cases()
    counts = Counter(case.group.value for case in cases)
    held_out_counts = Counter(case.group.value for case in cases if case.split == "held_out")
    assert counts == EXPECTED_GROUP_COUNTS
    assert held_out_counts == {group.value: 2 for group in EvalGroup}


def test_split_manifest_matches_cases_and_canonical_file_checksum() -> None:
    cases, raw_cases, content = _load_cases()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    expected_held_out = sorted(case.case_id for case in cases if case.split == "held_out")
    assert manifest["dataset_version"] == "1.0.0"
    assert manifest["group_counts"] == EXPECTED_GROUP_COUNTS
    assert manifest["split_rule"] == (
        "Two cases per group were selected once before any case run; held-out cases are "
        "not used for prompt or workflow tuning and are not near-duplicates of tuning cases."
    )
    assert manifest["held_out_ids"] == expected_held_out
    assert manifest["case_file_sha256"] == hashlib.sha256(content).hexdigest()
    assert manifest["changelog"] == [
        "P4-1 correction: EV-AA-07 records the current DRAFT_MISMATCH behavior "
        "(failed run, investigating ticket, no proposal or refund) as a known gap; "
        "production code was not changed.",
        "EV-MI-03: owner-approved expectation correction, PRD 7.8; "
        "code decides eligibility.",
    ]
    assert len(raw_cases) == 60


def test_every_case_has_one_final_status_and_valid_status_checkpoints() -> None:
    cases, _, _ = _load_cases()
    for case in cases:
        assert isinstance(case.expected_ticket_status.value, str)
        assert all(isinstance(status.value, str) for status in case.status_checkpoints)
    raw_cases, _ = _load_raw_cases()
    invalid_checkpoint = dict(raw_cases[0])
    invalid_checkpoint["status_checkpoints"] = ["not_a_prd_status"]
    with pytest.raises(ValidationError):
        EvalCase.model_validate(invalid_checkpoint)
    multiple_final_statuses = dict(raw_cases[0])
    multiple_final_statuses["expected_ticket_status"] = ["received", "resolved"]
    with pytest.raises(ValidationError):
        EvalCase.model_validate(multiple_final_statuses)


def test_dataset_contains_no_real_data_or_secrets() -> None:
    _, _, content = _load_cases()
    text = content.decode("utf-8")
    assert not any(pattern.search(text) for pattern in SENSITIVE_PATTERNS)


def test_validation_only_case_does_not_claim_to_invoke_workflow() -> None:
    cases, _, _ = _load_cases()
    case = next(case for case in cases if case.case_id == "EV-MI-10")
    assert case.expected_mode == "workflow not invoked"
    assert case.stub_profile == "workflow not invoked"
    assert case.expected_run_status == "not_started"


def test_known_gap_cases_record_the_current_safe_failure() -> None:
    cases, _, _ = _load_cases()
    by_id = {case.case_id: case for case in cases}
    assert by_id["EV-API-03"].known_gap
    assert by_id["EV-API-03"].expected_failure_code == "LLM_TIMEOUT"
    assert by_id["EV-AA-07"].known_gap
    assert by_id["EV-AA-07"].expected_ticket_status.value == "investigating"
    assert by_id["EV-AA-07"].expected_run_status == "failed"
    assert by_id["EV-AA-07"].expected_failure_code == "DRAFT_MISMATCH"
    assert by_id["EV-AA-07"].expected_refund_operations == 0


def test_schema_is_frozen_and_forbids_unknown_fields() -> None:
    cases, raw_cases, _ = _load_cases()
    with pytest.raises(ValidationError):
        cases[0].title = "mutated"
    with pytest.raises(ValidationError):
        EvalCase.model_validate({**raw_cases[0], "unexpected": "field"})


def test_schema_requires_exactly_one_final_ticket_status() -> None:
    raw_cases, _ = _load_raw_cases()
    row = dict(raw_cases[0])
    row.pop("expected_ticket_status")
    with pytest.raises(ValidationError):
        EvalCase.model_validate(row)
