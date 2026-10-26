"""Pure eligibility decisions from verified facts and versioned policy values."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.enums import (
    ComplaintCategory,
    EligibilityOutcome,
    InspectionStatus,
    ReasonCode,
    ReturnStatus,
)
from app.domain.money import require_non_negative_amount, require_positive_amount
from app.policies.policy_documents import PolicyDocument
from app.services.policy_params import (
    PolicyParameters,
    parse_rule_params,
    select_primary_policy,
)


@dataclass(frozen=True)
class EligibilityFacts:
    """The trusted, typed facts needed for one refund eligibility decision."""

    category: ComplaintCategory
    purchase_at: datetime
    delivered_at: datetime | None
    ticket_created_at: datetime
    return_status: ReturnStatus
    requested_at: datetime | None
    received_at: datetime | None
    inspection_status: InspectionStatus
    has_description: bool
    photo_count: int
    item_amounts_paise: tuple[int, ...]
    order_paid_amount_paise: int
    succeeded_refunds_paise: int
    reserved_other_operations_paise: int
    active_refund_for_return: bool
    ownership_verified: bool
    order_verified: bool
    facts_verified: bool


@dataclass(frozen=True)
class EligibilityResult:
    """One frozen PRD outcome, optional reason, and integer-paise amount."""

    outcome: EligibilityOutcome
    reason: ReasonCode | None
    amount_paise: int | None = None


class NotApplicableError(ValueError):
    """Raised when the refund eligibility engine receives an order-status ticket."""


def evaluate_eligibility(
    facts: EligibilityFacts,
    documents: tuple[PolicyDocument, ...],
    *,
    now: datetime,
) -> EligibilityResult:
    """Return exactly one deterministic decision without reading external state."""
    if facts.category is ComplaintCategory.ORDER_STATUS:
        raise NotApplicableError("order_status tickets do not use refund eligibility")
    _require_aware("now", now)
    _validate_fact_timestamps(facts)
    if facts.photo_count < 0:
        raise ValueError("photo_count must be non-negative")

    if not facts.ownership_verified or not facts.order_verified or not facts.facts_verified:
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.ORDER_NOT_VERIFIED)

    policy_lookup = select_primary_policy(facts.category, facts.purchase_at, documents)
    if policy_lookup.reason is not None:
        return _decision(EligibilityOutcome.ESCALATE, policy_lookup.reason)
    if policy_lookup.policy is None:
        raise AssertionError("a successful policy lookup must include its policy")
    parameters = parse_rule_params(policy_lookup.policy.rule_params)

    if facts.delivered_at is None:
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.DELIVERY_DATE_MISSING)

    if _facts_conflict(facts, now):
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.FACTS_CONFLICT)

    if facts.category is ComplaintCategory.REFUND_REQUEST:
        window_result = _standard_return_window(facts, parameters)
        if window_result is not None:
            return window_result
    else:
        damage_result = _damage_report_window(facts, parameters)
        if damage_result is not None:
            return damage_result
        if not facts.has_description or facts.photo_count == 0:
            return _decision(EligibilityOutcome.NEEDS_INFORMATION, ReasonCode.EVIDENCE_MISSING)

    return_result = _return_status_result(facts.return_status)
    if return_result is not None:
        return return_result

    inspection_result = _inspection_result(facts.category, facts.inspection_status)
    if inspection_result is not None:
        return inspection_result

    # A succeeded operation remains active for this return, so detect it before balance math.
    if facts.active_refund_for_return:
        return _decision(EligibilityOutcome.INELIGIBLE, ReasonCode.DUPLICATE_ACTIVE_REFUND)

    # V1 refunds are whole-order only, so this sums every order item's paid amount.
    computed_amount = sum(
        require_positive_amount(item_amount) for item_amount in facts.item_amounts_paise
    )
    require_positive_amount(computed_amount)
    paid_amount = require_positive_amount(facts.order_paid_amount_paise)
    succeeded_refunds = require_non_negative_amount(facts.succeeded_refunds_paise)
    reserved_amount = require_non_negative_amount(facts.reserved_other_operations_paise)
    # The recorded order-paid amount is the balance ceiling, even if item totals differ.
    available_balance = paid_amount - succeeded_refunds - reserved_amount
    if computed_amount > available_balance:
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.AMOUNT_EXCEEDS_BALANCE)

    return EligibilityResult(
        outcome=EligibilityOutcome.ELIGIBLE,
        reason=None,
        amount_paise=require_positive_amount(computed_amount),
    )


def _standard_return_window(
    facts: EligibilityFacts, parameters: PolicyParameters
) -> EligibilityResult | None:
    if facts.requested_at is None:
        return None
    delivered_at = facts.delivered_at
    assert delivered_at is not None
    delivered_date = delivered_at.astimezone(parameters.store_timezone).date()
    requested_date = facts.requested_at.astimezone(parameters.store_timezone).date()
    if (requested_date - delivered_date).days > parameters.return_window_days:
        return _decision(EligibilityOutcome.INELIGIBLE, ReasonCode.RETURN_WINDOW_EXPIRED)
    return None


def _damage_report_window(
    facts: EligibilityFacts, parameters: PolicyParameters
) -> EligibilityResult | None:
    delivered_at = facts.delivered_at
    assert delivered_at is not None
    deadline = delivered_at + timedelta(hours=parameters.damage_report_window_hours)
    if facts.ticket_created_at > deadline:
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.DAMAGE_WINDOW_EXPIRED)
    return None


def _return_status_result(status: ReturnStatus) -> EligibilityResult | None:
    if status is ReturnStatus.IN_TRANSIT:
        return _decision(EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.RETURN_IN_TRANSIT)
    if status is ReturnStatus.NOT_REQUESTED:
        return _decision(EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.RETURN_NOT_RECEIVED)
    if status is ReturnStatus.UNKNOWN:
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.RETURN_STATUS_UNKNOWN)
    return None


def _inspection_result(
    category: ComplaintCategory, status: InspectionStatus
) -> EligibilityResult | None:
    if status is InspectionStatus.PASSED:
        return None
    if status is InspectionStatus.NOT_INSPECTED:
        return _decision(EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.INSPECTION_PENDING)
    if status is InspectionStatus.UNKNOWN:
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.CONDITION_UNKNOWN)
    if category is ComplaintCategory.DAMAGED_ITEM:
        return _decision(EligibilityOutcome.ESCALATE, ReasonCode.INSPECTION_FAILED)
    return _decision(EligibilityOutcome.INELIGIBLE, ReasonCode.INSPECTION_FAILED)


def _facts_conflict(facts: EligibilityFacts, now: datetime) -> bool:
    delivered_at = facts.delivered_at
    if delivered_at is None:
        return False
    return (
        delivered_at > now
        or (facts.requested_at is not None and facts.requested_at < delivered_at)
        or (facts.return_status is ReturnStatus.RECEIVED and facts.received_at is None)
    )


def _validate_fact_timestamps(facts: EligibilityFacts) -> None:
    timestamps = {
        "purchase_at": facts.purchase_at,
        "ticket_created_at": facts.ticket_created_at,
        "delivered_at": facts.delivered_at,
        "requested_at": facts.requested_at,
        "received_at": facts.received_at,
    }
    for name, timestamp in timestamps.items():
        if timestamp is not None:
            _require_aware(name, timestamp)


def _require_aware(name: str, timestamp: datetime) -> None:
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _decision(outcome: EligibilityOutcome, reason: ReasonCode) -> EligibilityResult:
    return EligibilityResult(outcome=outcome, reason=reason)
