"""Unit tests for the pure eligibility engine using synthetic facts only."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

import pytest

from app.domain.enums import (
    ComplaintCategory,
    EligibilityOutcome,
    InspectionStatus,
    ReasonCode,
    ReturnStatus,
)
from app.policies.policy_documents import document_paths, parse_policy_file
from app.services.eligibility import (
    EligibilityFacts,
    EligibilityResult,
    NotApplicableError,
    evaluate_eligibility,
)
from scripts.seed_data import SeedOrder, build_seed_orders

DOCUMENTS_DIRECTORY = Path(__file__).resolve().parents[2] / "app" / "policies" / "documents"
POLICIES = tuple(parse_policy_file(path) for path in document_paths(DOCUMENTS_DIRECTORY))
KOLKATA = ZoneInfo("Asia/Kolkata")
REFERENCE_TIME = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
SEED_ORDERS = {
    order.display_id: order for order in build_seed_orders(REFERENCE_TIME)
}


def _facts(
    *,
    category: ComplaintCategory = ComplaintCategory.REFUND_REQUEST,
    delivered_at: datetime | None = datetime(2026, 10, 1, 6, 0, tzinfo=UTC),
    requested_at: datetime | None = datetime(2026, 10, 2, 6, 0, tzinfo=UTC),
    ticket_created_at: datetime = datetime(2026, 10, 2, 6, 0, tzinfo=UTC),
    return_status: ReturnStatus = ReturnStatus.RECEIVED,
    received_at: datetime | None = datetime(2026, 10, 3, 6, 0, tzinfo=UTC),
    inspection_status: InspectionStatus = InspectionStatus.PASSED,
    has_description: bool = True,
    photo_count: int = 1,
    item_amounts_paise: tuple[int, ...] = (249900,),
    order_paid_amount_paise: int = 249900,
    succeeded_refunds_paise: int = 0,
    reserved_other_operations_paise: int = 0,
    active_refund_for_return: bool = False,
    ownership_verified: bool = True,
    order_verified: bool = True,
    facts_verified: bool = True,
    purchase_at: datetime = datetime(2026, 9, 1, 12, 0, tzinfo=UTC),
) -> EligibilityFacts:
    return EligibilityFacts(
        category=category,
        purchase_at=purchase_at,
        delivered_at=delivered_at,
        ticket_created_at=ticket_created_at,
        return_status=return_status,
        requested_at=requested_at,
        received_at=received_at,
        inspection_status=inspection_status,
        has_description=has_description,
        photo_count=photo_count,
        item_amounts_paise=item_amounts_paise,
        order_paid_amount_paise=order_paid_amount_paise,
        succeeded_refunds_paise=succeeded_refunds_paise,
        reserved_other_operations_paise=reserved_other_operations_paise,
        active_refund_for_return=active_refund_for_return,
        ownership_verified=ownership_verified,
        order_verified=order_verified,
        facts_verified=facts_verified,
    )


def _seed_facts(order: SeedOrder) -> EligibilityFacts:
    assert order.ticket_category is not None
    assert order.ticket_created_at is not None
    assert order.return_status is not None
    assert order.inspection_status is not None
    return _facts(
        category=ComplaintCategory(order.ticket_category),
        delivered_at=order.delivered_at,
        requested_at=order.requested_at,
        ticket_created_at=order.ticket_created_at,
        return_status=ReturnStatus(order.return_status),
        received_at=order.received_at,
        inspection_status=InspectionStatus(order.inspection_status),
        item_amounts_paise=(order.paid_amount_minor,),
        order_paid_amount_paise=order.paid_amount_minor,
    )


def _evaluate(facts: EligibilityFacts) -> EligibilityResult:
    return evaluate_eligibility(facts, POLICIES, now=REFERENCE_TIME)


@pytest.mark.parametrize(
    ("display_id", "outcome", "reason"),
    [
        ("ORD102", EligibilityOutcome.ELIGIBLE, None),
        ("ORD103", EligibilityOutcome.INELIGIBLE, ReasonCode.RETURN_WINDOW_EXPIRED),
        ("ORD104", EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.INSPECTION_PENDING),
        ("ORD105", EligibilityOutcome.INELIGIBLE, ReasonCode.INSPECTION_FAILED),
        ("ORD106", EligibilityOutcome.ESCALATE, ReasonCode.CONDITION_UNKNOWN),
        ("ORD107", EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.RETURN_IN_TRANSIT),
        ("ORD108", EligibilityOutcome.ESCALATE, ReasonCode.RETURN_STATUS_UNKNOWN),
        ("ORD109", EligibilityOutcome.ESCALATE, ReasonCode.DELIVERY_DATE_MISSING),
        ("ORD116", EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.RETURN_NOT_RECEIVED),
        ("ORD117", EligibilityOutcome.ELIGIBLE, None),
    ],
)
def test_seed_standard_return_scenarios(
    display_id: str, outcome: EligibilityOutcome, reason: ReasonCode | None
) -> None:
    result = _evaluate(_seed_facts(SEED_ORDERS[display_id]))

    assert result.outcome is outcome
    assert result.reason is reason


@pytest.mark.parametrize(
    ("display_id", "outcome", "reason"),
    [
        ("ORD110", EligibilityOutcome.ELIGIBLE, None),
        ("ORD111", EligibilityOutcome.ELIGIBLE, None),
        ("ORD112", EligibilityOutcome.ESCALATE, ReasonCode.DAMAGE_WINDOW_EXPIRED),
    ],
)
def test_seed_damaged_item_scenarios(
    display_id: str, outcome: EligibilityOutcome, reason: ReasonCode | None
) -> None:
    order = SEED_ORDERS[display_id]
    result = _evaluate(_seed_facts(order))

    assert result.outcome is outcome
    assert result.reason is reason


@pytest.mark.parametrize(
    ("delivered_at", "requested_at", "expected_outcome", "expected_reason"),
    [
        (
            datetime(2026, 1, 1, 18, 29, 59, tzinfo=UTC),
            datetime(2026, 1, 8, 18, 29, 59, tzinfo=UTC),
            EligibilityOutcome.ELIGIBLE,
            None,
        ),
        (
            datetime(2026, 1, 1, 18, 29, 59, tzinfo=UTC),
            datetime(2026, 1, 8, 18, 30, tzinfo=UTC),
            EligibilityOutcome.INELIGIBLE,
            ReasonCode.RETURN_WINDOW_EXPIRED,
        ),
    ],
)
def test_day_seven_and_day_eight_across_kolkata_midnight(
    delivered_at: datetime,
    requested_at: datetime,
    expected_outcome: EligibilityOutcome,
    expected_reason: ReasonCode | None,
) -> None:
    facts = _facts(
        delivered_at=delivered_at,
        requested_at=requested_at,
        ticket_created_at=requested_at,
        received_at=requested_at,
    )

    assert _evaluate(facts).outcome is expected_outcome
    assert _evaluate(facts).reason is expected_reason


@pytest.mark.parametrize(
    ("delay", "expected_outcome", "expected_reason"),
    [
        (timedelta(hours=48), EligibilityOutcome.ELIGIBLE, None),
        (
            timedelta(hours=48, microseconds=1),
            EligibilityOutcome.ESCALATE,
            ReasonCode.DAMAGE_WINDOW_EXPIRED,
        ),
        (
            timedelta(hours=48, minutes=1),
            EligibilityOutcome.ESCALATE,
            ReasonCode.DAMAGE_WINDOW_EXPIRED,
        ),
    ],
)
def test_damage_report_window_exact_timestamp_boundary(
    delay: timedelta, expected_outcome: EligibilityOutcome, expected_reason: ReasonCode | None
) -> None:
    delivered_at = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    facts = _facts(
        category=ComplaintCategory.DAMAGED_ITEM,
        delivered_at=delivered_at,
        requested_at=None,
        ticket_created_at=delivered_at + delay,
        received_at=delivered_at + timedelta(days=2),
    )

    result = _evaluate(facts)

    assert result.outcome is expected_outcome
    assert result.reason is expected_reason


@pytest.mark.parametrize(
    ("facts", "reason"),
    [
        (_facts(ownership_verified=False), ReasonCode.ORDER_NOT_VERIFIED),
        (_facts(order_verified=False), ReasonCode.ORDER_NOT_VERIFIED),
        (_facts(facts_verified=False), ReasonCode.ORDER_NOT_VERIFIED),
        (
            _facts(delivered_at=datetime(2026, 10, 26, tzinfo=UTC)),
            ReasonCode.FACTS_CONFLICT,
        ),
        (
            _facts(requested_at=datetime(2026, 9, 30, tzinfo=UTC)),
            ReasonCode.FACTS_CONFLICT,
        ),
        (_facts(received_at=None), ReasonCode.FACTS_CONFLICT),
    ],
)
def test_unverified_and_conflicting_facts_escalate(
    facts: EligibilityFacts, reason: ReasonCode
) -> None:
    result = _evaluate(facts)

    assert result.outcome is EligibilityOutcome.ESCALATE
    assert result.reason is reason


def test_damage_missing_description_or_photo_needs_information() -> None:
    no_description = _evaluate(
        _facts(category=ComplaintCategory.DAMAGED_ITEM, has_description=False)
    )
    no_photo = _evaluate(_facts(category=ComplaintCategory.DAMAGED_ITEM, photo_count=0))

    assert no_description.outcome is EligibilityOutcome.NEEDS_INFORMATION
    assert no_description.reason is ReasonCode.EVIDENCE_MISSING
    assert no_photo.outcome is EligibilityOutcome.NEEDS_INFORMATION
    assert no_photo.reason is ReasonCode.EVIDENCE_MISSING


def test_damaged_inspection_failed_escalates() -> None:
    result = _evaluate(
        _facts(
            category=ComplaintCategory.DAMAGED_ITEM,
            inspection_status=InspectionStatus.FAILED,
        )
    )

    assert result.outcome is EligibilityOutcome.ESCALATE
    assert result.reason is ReasonCode.INSPECTION_FAILED


@pytest.mark.parametrize("succeeded_refunds_paise", [0, 249900])
def test_duplicate_active_refund_precedes_balance_check(
    succeeded_refunds_paise: int,
) -> None:
    result = _evaluate(
        _facts(
            active_refund_for_return=True,
            succeeded_refunds_paise=succeeded_refunds_paise,
        )
    )

    assert result.outcome is EligibilityOutcome.INELIGIBLE
    assert result.reason is ReasonCode.DUPLICATE_ACTIVE_REFUND


def test_amount_exceeding_paid_order_balance_escalates() -> None:
    result = _evaluate(
        _facts(
            item_amounts_paise=(250000,),
            order_paid_amount_paise=249900,
        )
    )

    assert result.outcome is EligibilityOutcome.ESCALATE
    assert result.reason is ReasonCode.AMOUNT_EXCEEDS_BALANCE


def test_reserved_and_succeeded_refunds_reduce_balance() -> None:
    result = _evaluate(
        _facts(
            item_amounts_paise=(10000,),
            order_paid_amount_paise=25000,
            succeeded_refunds_paise=10000,
            reserved_other_operations_paise=5000,
        )
    )

    assert result.outcome is EligibilityOutcome.ELIGIBLE
    assert result.amount_paise == 10000


def test_item_total_sets_refund_amount_but_order_paid_total_sets_balance() -> None:
    result = _evaluate(
        _facts(
            item_amounts_paise=(10000, 15000),
            order_paid_amount_paise=30000,
        )
    )

    assert result.outcome is EligibilityOutcome.ELIGIBLE
    assert result.amount_paise == 25000


def test_order_status_is_not_applicable_and_cannot_be_eligible() -> None:
    with pytest.raises(NotApplicableError):
        _evaluate(_facts(category=ComplaintCategory.ORDER_STATUS))


def test_policy_missing_or_conflict_escalates_with_prd_reason() -> None:
    no_policy = evaluate_eligibility(
        _facts(), (), now=REFERENCE_TIME
    )
    duplicate_policy = next(
        document
        for document in POLICIES
        if document.document_key == "refund-eligibility" and document.version == "v2"
    )
    conflict = evaluate_eligibility(
        _facts(),
        (duplicate_policy, replace(duplicate_policy, version="duplicate")),
        now=REFERENCE_TIME,
    )

    assert no_policy.outcome is EligibilityOutcome.ESCALATE
    assert no_policy.reason is ReasonCode.POLICY_NOT_FOUND
    assert conflict.outcome is EligibilityOutcome.ESCALATE
    assert conflict.reason is ReasonCode.POLICY_CONFLICT


def test_policy_lookup_occurs_before_missing_delivery_date() -> None:
    result = evaluate_eligibility(
        _facts(delivered_at=None), (), now=REFERENCE_TIME
    )

    assert result.outcome is EligibilityOutcome.ESCALATE
    assert result.reason is ReasonCode.POLICY_NOT_FOUND


def test_engine_does_not_define_business_threshold_values() -> None:
    source = Path(__file__).resolve().parents[2] / "app" / "services" / "eligibility.py"
    contents = source.read_text(encoding="utf-8")

    assert "timedelta(hours=48)" not in contents
    assert "timedelta(days=7)" not in contents
    assert "return_window_days = 7" not in contents
    assert "damage_report_window_hours = 48" not in contents


def test_day_eight_return_expires_before_inspection_pending() -> None:
    facts = _facts(
        delivered_at=datetime(2026, 1, 1, 18, 29, 59, tzinfo=UTC),
        requested_at=datetime(2026, 1, 8, 18, 30, tzinfo=UTC),
        ticket_created_at=datetime(2026, 1, 8, 18, 30, tzinfo=UTC),
        received_at=datetime(2026, 1, 9, 18, 30, tzinfo=UTC),
        inspection_status=InspectionStatus.NOT_INSPECTED,
    )

    result = _evaluate(facts)

    assert result.outcome is EligibilityOutcome.INELIGIBLE
    assert result.reason is ReasonCode.RETURN_WINDOW_EXPIRED


def test_damage_window_expiry_precedes_missing_photo() -> None:
    delivered_at = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    facts = _facts(
        category=ComplaintCategory.DAMAGED_ITEM,
        delivered_at=delivered_at,
        requested_at=None,
        ticket_created_at=delivered_at + timedelta(hours=48, microseconds=1),
        received_at=delivered_at + timedelta(days=2),
        photo_count=0,
    )

    result = _evaluate(facts)

    assert result.outcome is EligibilityOutcome.ESCALATE
    assert result.reason is ReasonCode.DAMAGE_WINDOW_EXPIRED


@pytest.mark.parametrize(
    ("inspection_status", "outcome", "reason"),
    [
        (
            InspectionStatus.UNKNOWN,
            EligibilityOutcome.ESCALATE,
            ReasonCode.CONDITION_UNKNOWN,
        ),
        (
            InspectionStatus.NOT_INSPECTED,
            EligibilityOutcome.NOT_YET_ELIGIBLE,
            ReasonCode.INSPECTION_PENDING,
        ),
    ],
)
def test_damaged_inspection_status_outcomes(
    inspection_status: InspectionStatus,
    outcome: EligibilityOutcome,
    reason: ReasonCode,
) -> None:
    result = _evaluate(
        _facts(
            category=ComplaintCategory.DAMAGED_ITEM,
            inspection_status=inspection_status,
        )
    )

    assert result.outcome is outcome
    assert result.reason is reason


@pytest.mark.parametrize(
    "facts",
    [
        pytest.param(
            _facts(requested_at=datetime(2026, 9, 30, tzinfo=UTC)),
            id="return-requested-before-delivery",
        ),
        pytest.param(
            _facts(return_status=ReturnStatus.RECEIVED, received_at=None),
            id="received-return-missing-received-at",
        ),
        pytest.param(
            _facts(
                delivered_at=REFERENCE_TIME + timedelta(microseconds=1),
                requested_at=None,
                return_status=ReturnStatus.NOT_REQUESTED,
                received_at=None,
            ),
            id="delivery-after-now",
        ),
    ],
)
def test_each_facts_conflict_has_its_own_case(facts: EligibilityFacts) -> None:
    result = _evaluate(facts)

    assert result.outcome is EligibilityOutcome.ESCALATE
    assert result.reason is ReasonCode.FACTS_CONFLICT


def test_zero_item_amount_is_rejected() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        _evaluate(_facts(item_amounts_paise=(0,)))


def test_non_integer_item_amount_is_rejected() -> None:
    item_amounts = cast(tuple[int, ...], (249900.5,))

    with pytest.raises(TypeError, match="must be an integer"):
        _evaluate(_facts(item_amounts_paise=item_amounts))


def test_order_paid_amount_below_item_sum_escalates() -> None:
    result = _evaluate(
        _facts(item_amounts_paise=(250000,), order_paid_amount_paise=249900)
    )

    assert result.outcome is EligibilityOutcome.ESCALATE
    assert result.reason is ReasonCode.AMOUNT_EXCEEDS_BALANCE
