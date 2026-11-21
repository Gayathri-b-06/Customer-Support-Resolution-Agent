"""Load database facts for one ticket before calling the pure eligibility engine."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.models import RefundOperation
from app.db.repositories import eligibility_repository as repository
from app.domain.enums import (
    ComplaintCategory,
    EligibilityOutcome,
    InspectionStatus,
    ReasonCode,
    RefundOperationStatus,
    ReturnStatus,
)
from app.domain.state_machines import RESERVED_REFUND_STATUSES
from app.services.eligibility import EligibilityFacts, EligibilityResult, NotApplicableError
from app.services.ownership import NotFoundError, order_for_customer_ticket, ticket_for_customer
from app.services.policy_params import PolicyVersion


class MultipleReturnsError(ValueError):
    """The order has multiple returns, so choosing one would invent a business rule."""


@dataclass(frozen=True)
class LoadedEligibilityInput:
    facts: EligibilityFacts
    policies: tuple[PolicyVersion, ...]


def load_eligibility_input(
    session: Session,
    ticket_display_id: str,
    signed_in_customer_id: UUID,
    *,
    excluded_refund_operation_id: UUID | None = None,
) -> LoadedEligibilityInput | EligibilityResult:
    try:
        ticket = ticket_for_customer(session, signed_in_customer_id, ticket_display_id)
        order = order_for_customer_ticket(session, signed_in_customer_id, ticket_display_id)
    except NotFoundError:
        return _not_verified()

    category = ComplaintCategory(ticket.category)
    if category is ComplaintCategory.ORDER_STATUS:
        raise NotApplicableError("order_status tickets do not use refund eligibility")

    returns = repository.list_returns(session, order.id)
    if len(returns) > 1:
        raise MultipleReturnsError("order has multiple return rows")
    current_return = returns[0] if returns else None
    items = repository.list_order_items(session, order.id)
    evidence = repository.list_ticket_evidence(session, ticket.id)
    operations = repository.list_order_refund_operations(session, order.id)
    if excluded_refund_operation_id is not None:
        operations = tuple(
            operation for operation in operations if operation.id != excluded_refund_operation_id
        )
    succeeded_refunds, reserved_other, active_for_return = _summarize_operations(
        operations, current_return.id if current_return is not None else None
    )

    facts = EligibilityFacts(
        category=category,
        purchase_at=order.purchased_at,
        delivered_at=order.delivered_at,
        ticket_created_at=ticket.created_at,
        return_status=(
            ReturnStatus(current_return.status)
            if current_return is not None
            else ReturnStatus.NOT_REQUESTED
        ),
        requested_at=current_return.requested_at if current_return is not None else None,
        received_at=current_return.received_at if current_return is not None else None,
        inspection_status=(
            InspectionStatus(current_return.inspection_status)
            if current_return is not None
            else InspectionStatus.NOT_INSPECTED
        ),
        has_description=any(row.kind == "description" for row in evidence),
        photo_count=sum(row.kind == "photo" for row in evidence),
        item_amounts_paise=tuple(item.paid_amount_minor for item in items),
        order_paid_amount_paise=order.paid_amount_minor,
        succeeded_refunds_paise=succeeded_refunds,
        reserved_other_operations_paise=reserved_other,
        active_refund_for_return=active_for_return,
        ownership_verified=True,
        order_verified=True,
        facts_verified=True,
    )
    return LoadedEligibilityInput(facts=facts, policies=repository.list_policy_versions(session))


def _summarize_operations(
    operations: tuple[RefundOperation, ...], current_return_id: UUID | None
) -> tuple[int, int, bool]:
    succeeded_refunds = sum(
        operation.amount_minor
        for operation in operations
        if operation.status == RefundOperationStatus.SUCCEEDED.value
    )
    reserved_other = sum(
        operation.amount_minor
        for operation in operations
        if operation.return_id != current_return_id
        and RefundOperationStatus(operation.status) in RESERVED_REFUND_STATUSES
    )
    active_for_return = any(
        operation.return_id == current_return_id
        and operation.status
        not in {RefundOperationStatus.FAILED.value, RefundOperationStatus.CANCELLED.value}
        for operation in operations
    )
    return succeeded_refunds, reserved_other, active_for_return


def _not_verified() -> EligibilityResult:
    return EligibilityResult(EligibilityOutcome.ESCALATE, ReasonCode.ORDER_NOT_VERIFIED)
