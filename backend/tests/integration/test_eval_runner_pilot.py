"""Guarded six-case pipeline-correctness pilot using real PostgreSQL and local mock."""

from __future__ import annotations

import json
import logging
import os

import pytest

from evals.run_evals import CASE_EXCEPTION_TYPES, PILOT_CASE_IDS, REPORT_PATH, run_pilot

pytestmark = pytest.mark.integration


def test_six_case_pilot_asserts_real_workflow_and_provider_state(
    caplog: pytest.LogCaptureFixture,
) -> None:
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("Set TEST_DATABASE_URL to the guarded local test database for this test")

    with caplog.at_level(logging.WARNING, logger="evals.run_evals"):
        results = run_pilot()

    assert tuple(result.case_id for result in results) == PILOT_CASE_IDS
    failures = tuple(
        {
            "case_id": result.case_id,
            "assertions": tuple(item.value for item in result.failed_assertions),
        }
        for result in results
        if not result.passed
    )
    diagnostics = tuple(
        {"case_id": case_id, "exception_type": exception_type}
        for case_id, exception_type in sorted(CASE_EXCEPTION_TYPES.items())
    )
    assert not failures, f"Pilot case assertions={failures}; safe diagnostics={diagnostics}"
    lines = REPORT_PATH.read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(PILOT_CASE_IDS)
    records = tuple(json.loads(line) for line in lines)
    assert tuple(record["case_id"] for record in records) == PILOT_CASE_IDS
    assert all("simulated_reviewer_wait_seconds" in record for record in records)
    assert all("customer_text" not in line and "prompt" not in line for line in lines)
