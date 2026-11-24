from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.enums import TicketStatus
from evals.result_writer import (
    RESULT_FIELDS,
    AssertionCode,
    CallCounts,
    EvalResult,
    active_run_seconds,
    append_result,
    serialize_result,
)


def _result(**overrides: object) -> EvalResult:
    values: dict[str, object] = {
        "case_id": "EV-OS-01",
        "passed": True,
        "observed_mode": "fully_automated",
        "is_escalation": False,
        "held_out": False,
        "status_checkpoints_seen": (TicketStatus.RESOLVED,),
        "failed_assertions": (),
        "active_run_seconds": 1.5,
        "reset_seconds": 0.2,
        "simulated_reviewer_wait_seconds": 0.0,
        "total_elapsed_seconds": 1.5,
        "call_counts": CallCounts(llm=0, embedding=0, tools=0, payment_mock=0),
    }
    values.update(overrides)
    return EvalResult.model_validate(values)


def test_result_contains_only_the_allowlisted_fields_and_enum_assertions() -> None:
    line = serialize_result(_result())
    parsed = json.loads(line)
    assert set(parsed) == RESULT_FIELDS
    assert "prompt" not in line
    with pytest.raises(ValidationError):
        _result(failed_assertions=("model said something",))
    with pytest.raises(ValidationError):
        _result(prompt="synthetic prompt text")


def test_failed_result_uses_fixed_assertion_code_not_free_text() -> None:
    result = _result(
        passed=False,
        failed_assertions=(AssertionCode.MODE_MISMATCH,),
        held_out=True,
    )
    parsed = json.loads(serialize_result(result))
    assert parsed["failed_assertions"] == ["mode_mismatch"]
    assert parsed["held_out"] is True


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


def test_result_writer_appends_one_json_line(tmp_path: Path) -> None:
    path = tmp_path / "result.jsonl"
    append_result(path, _result())
    contents = path.read_text(encoding="utf-8")
    assert contents.endswith("\n")
    assert len(contents.splitlines()) == 1
    assert json.loads(contents) == json.loads(serialize_result(_result()))
