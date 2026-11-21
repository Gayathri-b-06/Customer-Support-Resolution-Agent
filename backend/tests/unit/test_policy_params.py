"""Unit tests for effective primary-policy selection and typed parameters."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.domain.enums import ComplaintCategory, ReasonCode
from app.policies.policy_documents import PolicyDocument, document_paths, parse_policy_file
from app.services.policy_params import (
    PRIMARY_POLICY_KEYS,
    REQUIRED_PARAMETER_NAMES,
    parse_rule_params,
    select_primary_policy,
)
from scripts.seed_data import build_seed_orders

DOCUMENTS_DIRECTORY = Path(__file__).resolve().parents[2] / "app" / "policies" / "documents"
POLICIES = tuple(parse_policy_file(path) for path in document_paths(DOCUMENTS_DIRECTORY))
KOLKATA = ZoneInfo("Asia/Kolkata")


def _refund_policy(version: str) -> PolicyDocument:
    return next(
        document
        for document in POLICIES
        if document.document_key == "refund-eligibility" and document.version == version
    )


def test_primary_policy_keys_exist_for_every_complaint_category() -> None:
    assert set(PRIMARY_POLICY_KEYS) == set(ComplaintCategory)
    assert set(PRIMARY_POLICY_KEYS.values()) <= {document.document_key for document in POLICIES}
    for category, key in PRIMARY_POLICY_KEYS.items():
        assert any(
            document.document_key == key and document.category == category.value
            for document in POLICIES
        )


def test_every_seeded_order_category_has_an_effective_primary_policy() -> None:
    orders = build_seed_orders(datetime(2026, 10, 25, 18, 20, tzinfo=UTC))

    for order in orders:
        assert order.ticket_category is not None
        category = ComplaintCategory(order.ticket_category)
        selected = select_primary_policy(
            category, datetime(2026, 10, 25, 18, 20, tzinfo=UTC), POLICIES
        )
        assert selected.reason is None, order.display_id
        assert selected.policy is not None, order.display_id


@pytest.mark.parametrize(
    ("purchase_at", "expected_version", "expected_window"),
    [
        (datetime(2024, 12, 31, 19, 0, tzinfo=UTC), "v2", 7),
        (datetime(2024, 12, 31, 18, 29, 59, tzinfo=UTC), "v1", 14),
        (datetime(2024, 12, 31, 18, 30, tzinfo=UTC), "v2", 7),
    ],
)
def test_policy_version_uses_purchase_kolkata_calendar_date(
    purchase_at: datetime, expected_version: str, expected_window: int
) -> None:
    selected = select_primary_policy(ComplaintCategory.REFUND_REQUEST, purchase_at, POLICIES)

    assert selected.reason is None
    assert selected.policy is not None
    assert selected.policy.version == expected_version
    assert selected.policy.rule_params["return_window_days"] == expected_window


def test_late_december_utc_purchase_on_january_first_in_kolkata_uses_new_version() -> None:
    purchase_at = datetime(2024, 12, 31, 19, 0, tzinfo=UTC)

    assert purchase_at.astimezone(KOLKATA).date().isoformat() == "2025-01-01"
    selected = select_primary_policy(ComplaintCategory.REFUND_REQUEST, purchase_at, POLICIES)

    assert selected.policy is not None
    assert selected.policy.version == "v2"


def test_policy_end_date_is_exclusive_for_kolkata_calendar_date() -> None:
    purchase_before_date_boundary = datetime(2024, 12, 31, 18, 29, 59, tzinfo=UTC)
    purchase_on_date_boundary = datetime(2024, 12, 31, 18, 30, tzinfo=UTC)

    older = select_primary_policy(
        ComplaintCategory.REFUND_REQUEST, purchase_before_date_boundary, POLICIES
    )
    newer = select_primary_policy(
        ComplaintCategory.REFUND_REQUEST, purchase_on_date_boundary, POLICIES
    )

    assert older.policy is not None and older.policy.version == "v1"
    assert older.policy.rule_params["return_window_days"] == 14
    assert newer.policy is not None and newer.policy.version == "v2"
    assert newer.policy.rule_params["return_window_days"] == 7


def test_primary_policy_lookup_reports_missing_and_conflicting_documents() -> None:
    purchase_at = datetime(2026, 1, 1, tzinfo=UTC)
    missing = select_primary_policy(ComplaintCategory.REFUND_REQUEST, purchase_at, ())
    overlapping = replace(_refund_policy("v2"), version="duplicate")
    conflict = select_primary_policy(
        ComplaintCategory.REFUND_REQUEST, purchase_at, (_refund_policy("v2"), overlapping)
    )

    assert missing.reason is ReasonCode.POLICY_NOT_FOUND
    assert conflict.reason is ReasonCode.POLICY_CONFLICT


def test_rule_parameter_parser_returns_a_typed_object() -> None:
    parameters = parse_rule_params(_refund_policy("v2").rule_params)

    assert parameters.return_window_days == 7
    assert parameters.damage_report_window_hours == 48
    assert parameters.reconciliation_max_age_hours == 24
    assert parameters.currency == "INR"
    assert parameters.store_timezone.key == "Asia/Kolkata"


@pytest.mark.parametrize(
    "change",
    [
        lambda values: values.pop("return_window_days"),
        lambda values: values.__setitem__("return_window_days", True),
        lambda values: values.__setitem__("damage_report_window_hours", "48"),
        lambda values: values.__setitem__("currency", 1),
        lambda values: values.__setitem__("store_timezone", "Not/AZone"),
    ],
)
def test_rule_parameter_parser_rejects_missing_or_wrong_types(change: object) -> None:
    values = dict(_refund_policy("v2").rule_params)
    assert set(values) == REQUIRED_PARAMETER_NAMES
    change(values)  # type: ignore[operator]

    with pytest.raises(ValueError):
        parse_rule_params(values)
