"""Unit tests for policy-file parsing and text-to-parameter consistency."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.policies.policy_documents import (
    REQUIRED_RULE_PARAMETER_NAMES,
    PolicyDocument,
    document_paths,
    parse_policy_file,
    parse_policy_text,
    validate_policy_document,
    validate_policy_set,
)
from scripts.seed_data import build_seed_orders

DOCUMENTS_DIRECTORY = Path(__file__).resolve().parents[2] / "app" / "policies" / "documents"
KOLKATA = ZoneInfo("Asia/Kolkata")


def _documents() -> tuple[PolicyDocument, ...]:
    return tuple(parse_policy_file(path) for path in document_paths(DOCUMENTS_DIRECTORY))


def test_policy_documents_have_complete_metadata_and_numbered_sections() -> None:
    documents = _documents()

    assert len(documents) == 6
    for document in documents:
        assert document.document_key
        assert document.version
        assert document.source_reference
        assert document.sections
        assert set(document.rule_params) == REQUIRED_RULE_PARAMETER_NAMES
        assert isinstance(document.rule_params["evidence_allowed_types"], list)
        assert document.effective_to is None or document.effective_from < document.effective_to


def test_policy_set_has_no_overlapping_versions() -> None:
    validate_policy_set(_documents())


def test_policy_checker_rejects_a_changed_parameter_table_value() -> None:
    source = (DOCUMENTS_DIRECTORY / "refund-eligibility-v2.md").read_text(encoding="utf-8")
    changed = source.replace("| `return_window_days` | 7 |", "| `return_window_days` | 8 |")

    with pytest.raises(ValueError, match="rule-parameter table disagrees"):
        validate_policy_document(parse_policy_text(changed, source_name="changed-table.md"))


def test_policy_checker_rejects_changed_stored_parameters() -> None:
    document = parse_policy_file(DOCUMENTS_DIRECTORY / "refund-eligibility-v2.md")
    changed_params = {**document.rule_params, "return_window_days": 8}

    with pytest.raises(ValueError, match="rule-parameter table disagrees"):
        validate_policy_document(replace(document, rule_params=changed_params))


def test_policy_checker_rejects_a_changed_narrative_value() -> None:
    source = (DOCUMENTS_DIRECTORY / "refund-eligibility-v2.md").read_text(encoding="utf-8")
    changed = source.replace("within 7 calendar days", "within 8 calendar days")

    with pytest.raises(ValueError, match="narrative value disagrees"):
        validate_policy_document(parse_policy_text(changed, source_name="changed-narrative.md"))


def test_reconciliation_age_policy_text_must_match_rule_parameter() -> None:
    source = (DOCUMENTS_DIRECTORY / "refund-eligibility-v2.md").read_text(encoding="utf-8")
    changed = source.replace(
        "The reconciliation age limit is 24 hours.",
        "The reconciliation age limit is 25 hours.",
    )

    with pytest.raises(
        ValueError,
        match="narrative value disagrees for reconciliation_max_age_hours",
    ):
        validate_policy_document(
            parse_policy_text(changed, source_name="changed-reconciliation.md")
        )


def test_seed_day_boundaries_match_current_refund_policy() -> None:
    documents = _documents()
    current_refund_policy = next(
        document
        for document in documents
        if document.document_key == "refund-eligibility" and document.version == "v2"
    )
    reference_time = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
    seed_orders = {order.display_id: order for order in build_seed_orders(reference_time)}
    window_days = current_refund_policy.rule_params["return_window_days"]

    assert window_days == 7
    assert seed_orders["ORD102"].delivered_at is not None
    assert seed_orders["ORD103"].delivered_at is not None
    assert seed_orders["ORD102"].requested_at is not None
    assert seed_orders["ORD103"].requested_at is not None
    day_seven_difference = (
        seed_orders["ORD102"].requested_at.astimezone(KOLKATA).date()
        - seed_orders["ORD102"].delivered_at.astimezone(KOLKATA).date()
    ).days
    day_eight_difference = (
        seed_orders["ORD103"].requested_at.astimezone(KOLKATA).date()
        - seed_orders["ORD103"].delivered_at.astimezone(KOLKATA).date()
    ).days
    assert day_seven_difference == window_days
    assert day_eight_difference == window_days + 1


def test_application_code_does_not_hardcode_policy_thresholds() -> None:
    application_directory = Path(__file__).resolve().parents[2] / "app"
    forbidden_patterns = (
        r"timedelta\(days\s*=\s*7\)",
        r"timedelta\(hours\s*=\s*48\)",
        r"return_window_days\s*[:=]\s*7",
        r"damage_report_window_hours\s*[:=]\s*48",
        r"approval_expiry_hours\s*[:=]\s*24",
        r"evidence_max_bytes\s*[:=]\s*5242880",
    )
    matches: list[str] = []
    for path in application_directory.rglob("*.py"):
        contents = path.read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            if re.search(pattern, contents):
                matches.append(f"{path.relative_to(application_directory)}: {pattern}")

    assert matches == []
