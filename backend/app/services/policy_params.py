"""Select an effective primary policy and parse its typed rule parameters."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.domain.clock import STORE_TIME_ZONE
from app.domain.enums import ComplaintCategory, ReasonCode

PRIMARY_POLICY_KEYS: Final[dict[ComplaintCategory, str]] = {
    ComplaintCategory.ORDER_STATUS: "shipping-delays",
    ComplaintCategory.REFUND_REQUEST: "refund-eligibility",
    ComplaintCategory.DAMAGED_ITEM: "damaged-products",
}

REQUIRED_PARAMETER_NAMES: Final[frozenset[str]] = frozenset(
    {
        "return_window_days",
        "damage_report_window_hours",
        "approval_expiry_hours",
        "reconciliation_max_age_hours",
        "evidence_max_bytes",
        "evidence_allowed_types",
        "store_timezone",
        "currency",
    }
)


@dataclass(frozen=True)
class PolicyParameters:
    """Validated values read from the selected policy version."""

    return_window_days: int
    damage_report_window_hours: int
    approval_expiry_hours: int
    reconciliation_max_age_hours: int
    evidence_max_bytes: int
    evidence_allowed_types: tuple[str, ...]
    store_timezone: ZoneInfo
    currency: str


class PolicyVersion(Protocol):
    """Fields shared by parsed policy files and rows loaded from PostgreSQL."""

    @property
    def document_key(self) -> str: ...

    @property
    def category(self) -> str: ...

    @property
    def effective_from(self) -> datetime: ...

    @property
    def effective_to(self) -> datetime | None: ...

    @property
    def rule_params(self) -> Mapping[str, object]: ...

    @property
    def version(self) -> str: ...


@dataclass(frozen=True)
class PolicyLookup:
    """A primary policy, or the PRD reason explaining why selection failed."""

    policy: PolicyVersion | None
    reason: ReasonCode | None


def parse_rule_params(values: Mapping[str, object]) -> PolicyParameters:
    """Reject missing, extra, or wrongly typed policy values before evaluation."""
    if set(values) != REQUIRED_PARAMETER_NAMES:
        raise ValueError("rule_params must contain exactly the required policy names")

    integer_names = (
        "return_window_days",
        "damage_report_window_hours",
        "approval_expiry_hours",
        "reconciliation_max_age_hours",
        "evidence_max_bytes",
    )
    integers: dict[str, int] = {}
    for name in integer_names:
        value = values[name]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"rule_params.{name} must be a positive integer")
        integers[name] = value

    evidence_types = values["evidence_allowed_types"]
    if not isinstance(evidence_types, list) or not all(
        isinstance(value, str) and value for value in evidence_types
    ):
        raise ValueError("rule_params.evidence_allowed_types must be a string list")

    timezone_name = values["store_timezone"]
    if not isinstance(timezone_name, str) or not timezone_name:
        raise ValueError("rule_params.store_timezone must be a non-empty string")
    try:
        store_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as error:
        raise ValueError("rule_params.store_timezone must name a known timezone") from error

    currency = values["currency"]
    if not isinstance(currency, str) or currency != "INR":
        raise ValueError("rule_params.currency must be INR")

    return PolicyParameters(
        return_window_days=integers["return_window_days"],
        damage_report_window_hours=integers["damage_report_window_hours"],
        approval_expiry_hours=integers["approval_expiry_hours"],
        reconciliation_max_age_hours=integers["reconciliation_max_age_hours"],
        evidence_max_bytes=integers["evidence_max_bytes"],
        evidence_allowed_types=tuple(evidence_types),
        store_timezone=store_timezone,
        currency=currency,
    )


def select_primary_policy(
    category: ComplaintCategory,
    purchase_at: datetime,
    documents: Sequence[PolicyVersion],
) -> PolicyLookup:
    """Select the one primary document effective on the purchase's Kolkata date."""
    if purchase_at.tzinfo is None:
        raise ValueError("purchase_at must be timezone-aware")

    purchase_date = purchase_at.astimezone(STORE_TIME_ZONE).date()
    document_key = PRIMARY_POLICY_KEYS[category]
    matching = tuple(
        document
        for document in documents
        if document.document_key == document_key
        and document.category == category.value
        and _is_effective_on(document, purchase_date)
    )
    if len(matching) > 1:
        return PolicyLookup(policy=None, reason=ReasonCode.POLICY_CONFLICT)
    if not matching:
        return PolicyLookup(policy=None, reason=ReasonCode.POLICY_NOT_FOUND)
    return PolicyLookup(policy=matching[0], reason=None)


def _is_effective_on(document: PolicyVersion, policy_date: date) -> bool:
    effective_from = _to_store_date(document.effective_from)
    effective_to = (
        _to_store_date(document.effective_to) if document.effective_to is not None else None
    )
    return effective_from <= policy_date and (effective_to is None or policy_date < effective_to)


def _to_store_date(timestamp: datetime) -> date:
    if timestamp.tzinfo is None:
        raise ValueError("policy effective dates must be timezone-aware")
    return timestamp.astimezone(STORE_TIME_ZONE).date()
