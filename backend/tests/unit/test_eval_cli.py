from __future__ import annotations

from pathlib import Path

import pytest

from evals.case_schema import EvalGroup
from evals.run_evals import (
    FULL_REPORT_PATH,
    PILOT_CASE_IDS,
    REPORT_DIRECTORY,
    build_argument_parser,
    output_path_for_selection,
    select_cases,
)
from evals.stub_profiles import load_case_profiles


def test_cli_selection_flags_are_mutually_exclusive() -> None:
    parser = build_argument_parser()

    assert parser.parse_args(["--all"]).all
    assert parser.parse_args(["--group", "order_status"]).group == "order_status"
    assert parser.parse_args(["--case", "EV-OS-01"]).case == "EV-OS-01"
    assert parser.parse_args(["--pilot"]).pilot
    with pytest.raises(SystemExit):
        parser.parse_args(["--all", "--pilot"])


def test_selection_filters_cases_and_keeps_held_out_cases_last() -> None:
    cases = load_case_profiles()

    all_cases = select_cases(cases, selection="all")
    group_cases = select_cases(cases, selection="group", value=EvalGroup.ORDER_STATUS.value)
    one_case = select_cases(cases, selection="case", value="EV-OS-01")
    pilot = select_cases(cases, selection="pilot")

    assert len(all_cases) == 60
    assert all(case.group is EvalGroup.ORDER_STATUS for case, _profile in group_cases)
    assert len(group_cases) == 10
    assert tuple(case.case_id for case, _profile in one_case) == ("EV-OS-01",)
    assert tuple(case.case_id for case, _profile in pilot) == PILOT_CASE_IDS
    assert all(case.split == "tuning" for case, _profile in all_cases[:48])
    assert all(case.split == "held_out" for case, _profile in all_cases[48:])
    assert all(case.split == "held_out" for case, _profile in group_cases[-2:])


def test_output_defaults_and_custom_paths_stay_under_reports(tmp_path: Path) -> None:
    assert output_path_for_selection("all", None, None) == FULL_REPORT_PATH.resolve()
    assert output_path_for_selection("pilot", None, None) == FULL_REPORT_PATH.resolve()
    assert (
        output_path_for_selection("group", "order_status", None)
        == FULL_REPORT_PATH.resolve()
    )
    assert output_path_for_selection("case", "EV-OS-01", None) == FULL_REPORT_PATH.resolve()
    assert output_path_for_selection(
        "all", None, REPORT_DIRECTORY / "custom.jsonl"
    ) == (REPORT_DIRECTORY / "custom.jsonl").resolve()
    with pytest.raises(ValueError, match="under backend/evals/reports"):
        output_path_for_selection("all", None, tmp_path / "outside.jsonl")


def test_run_cases_rejects_report_paths_outside_ignored_reports_before_database_access(
    tmp_path: Path,
) -> None:
    from evals.run_evals import run_cases

    with pytest.raises(ValueError, match="under backend/evals/reports"):
        run_cases((), tmp_path / "outside.jsonl")


def test_selection_rejects_unknown_group_and_case() -> None:
    cases = load_case_profiles()

    with pytest.raises(ValueError, match="matched no dataset cases"):
        select_cases(cases, selection="group", value="unknown")
    with pytest.raises(ValueError, match="matched no dataset cases"):
        select_cases(cases, selection="case", value="EV-OS-99")
