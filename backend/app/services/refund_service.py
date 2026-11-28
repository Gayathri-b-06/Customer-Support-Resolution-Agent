"""Reserve and execute one reviewer-approved refund safely."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.clients.errors import (
    PaymentIdempotencyConflictError,
    PaymentLookupNotFoundError,
    PaymentLookupUnavailableError,
    PaymentOutcomeUnknownError,
    PaymentRequestInvalidError,
    PaymentRequestNotSentError,
    ProviderClientError,
)
from app.clients.models import RefundResult, RefundStatus
from app.db.models.models import (
    ActionProposal,
    RefundOperation,
    Return,
    Ticket,
    WorkflowRun,
)
from app.db.repositories import (
    approval_repository,
    eligibility_repository,
    refund_repository,
    reviewer_repository,
)
from app.domain.clock import Clock
from app.domain.enums import (
    ComplaintCategory,
    RefundOperationStatus,
    RunStatus,
    TicketStatus,
)
from app.domain.state_machines import (
    RESERVED_REFUND_STATUSES,
    transition_refund_operation,
)
from app.services import (
    approval_service,
    audit_service,
    message_service,
    reviewer_service,
    run_service,
    ticket_service,
)
from app.services.policy_params import parse_rule_params, select_primary_policy

RECONCILIATION_DEADLOCK_RETRIES = 2
SUCCEEDED_TICKET_UPDATE_BATCH_SIZE = 100
logger = logging.getLogger(__name__)


class PaymentExecutor(Protocol):
    def create_refund(
        self,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> RefundResult: ...

    def get_refund_by_key(self, idempotency_key: str) -> RefundResult: ...


@dataclass(frozen=True)
class RefundExecutionResult:
    operation: RefundOperation
    run_status: RunStatus
    ticket_updated: bool
    provider_called: bool


class RefundExecutionError(RuntimeError):
    """A safe execution error without provider details."""

    reason_code = "REFUND_EXECUTION_INVALID"


@dataclass(frozen=True)
class RefundReconciliationResult:
    operation: RefundOperation | None
    ticket_updated: bool
    escalated: bool
    provider_called: bool


@dataclass(frozen=True)
class _ReconciliationContext:
    operation_id: UUID
    status: RefundOperationStatus
    key: str
    amount_minor: int
    currency: str
    provider_reference: str | None
    order_reference: str
    return_reference: str
    reconciliation_started_at: datetime | None
    reconciliation_max_age_hours: int


def execute_approved_refund(
    session: Session,
    approval_id: UUID,
    provider: PaymentExecutor,
    clock: Clock,
) -> RefundExecutionResult:
    """Commit a reservation before one provider call and persist its verified result."""
    now = clock.now_utc()
    if now.tzinfo is None:
        raise RefundExecutionError("refund clock must be timezone-aware")

    session.rollback()
    with session.begin():
        approval_candidate = approval_repository.get_approval(session, approval_id)
        if approval_candidate is None:
            raise RefundExecutionError("approved refund is unavailable")
        proposal_candidate = approval_repository.get_proposal(
            session, approval_candidate.proposal_id
        )
        run_candidate = (
            approval_repository.get_run(session, proposal_candidate.run_id)
            if proposal_candidate is not None
            else None
        )
        ticket_candidate = (
            approval_repository.get_ticket(session, run_candidate.ticket_id)
            if run_candidate is not None
            else None
        )
        if proposal_candidate is None or run_candidate is None or ticket_candidate is None:
            raise RefundExecutionError("approved refund is unavailable")

        # I lock Order -> Ticket -> Run -> Proposal -> Approval in both approval and refund paths.
        order = approval_repository.get_order(session, ticket_candidate.order_id, for_update=True)
        ticket = approval_repository.get_ticket(session, ticket_candidate.id, for_update=True)
        run = approval_repository.get_run(session, run_candidate.id, for_update=True)
        proposal = approval_repository.get_proposal(session, proposal_candidate.id, for_update=True)
        approval = approval_repository.get_approval(session, approval_id, for_update=True)
        if (
            order is None
            or ticket is None
            or run is None
            or proposal is None
            or approval is None
            or ticket.order_id != order.id
            or run.ticket_id != ticket.id
            or proposal.run_id != run.id
            or approval.proposal_id != proposal.id
        ):
            raise RefundExecutionError("approved refund is unavailable")

        existing = refund_repository.for_proposal(session, proposal.id, for_update=True)
        facts = approval_service.revalidate_approved_refund_for_execution(
            session,
            approval,
            proposal,
            run,
            ticket,
            order,
            now,
            excluded_refund_operation_id=existing.id if existing is not None else None,
        )
        returns = tuple(session.scalars(select(Return).where(Return.order_id == order.id)))
        if len(returns) != 1:
            raise approval_service.ApprovalFactsChangedError("current return facts are unavailable")
        current_return = returns[0]

        if existing is None:
            operations = refund_repository.list_for_order(session, order.id)
            available = available_balance_minor(order.paid_amount_minor, operations)
            amount = proposal.amount_minor
            if available < amount or amount != facts.proposal.amount_minor:
                raise approval_service.ApprovalFactsChangedError(
                    "refundable balance no longer covers the approved amount"
                )
            operation = RefundOperation(
                order_id=order.id,
                return_id=current_return.id,
                proposal_id=proposal.id,
                amount_minor=amount,
                currency=proposal.currency,
                idempotency_key=f"proposal:{proposal.id}",
                status=RefundOperationStatus.CREATED.value,
                created_at=now,
                updated_at=now,
            )
            session.add(operation)
            session.flush()
            _set_operation_status(operation, RefundOperationStatus.RESERVED, now)
            ticket_service.change_ticket_status(
                session,
                ticket.id,
                TicketStatus.AWAITING_REVIEW,
                TicketStatus.PROCESSING,
                now,
            )
            session.flush()
        else:
            operation = existing
            if operation.return_id != current_return.id or operation.order_id != order.id:
                raise RefundExecutionError("stored refund operation does not match approval")

        dispatch = operation.status == RefundOperationStatus.RESERVED.value
        operation_id = operation.id
        amount_minor = operation.amount_minor
        idempotency_key = operation.idempotency_key
        order_reference = order.display_id
        return_reference = f"RET-{current_return.id.hex}"
        currency = operation.currency
        session.flush()

    if not dispatch:
        session.rollback()
        persisted = refund_repository.for_id(session, operation_id)
        if persisted is None:
            raise RefundExecutionError("stored refund operation is unavailable")
        current_ticket = refund_repository.ticket_for_operation(session, operation_id)
        return _result(
            persisted,
            ticket_updated=_ticket_matches_operation(persisted, current_ticket),
            provider_called=False,
        )

    # I claim the persisted reservation separately; a submitted operation is P3-5's job.
    with session.begin():
        claimed = refund_repository.for_id(session, operation_id, for_update=True)
        if claimed is None:
            raise RefundExecutionError("stored refund operation is unavailable")
        dispatch = claimed.status == RefundOperationStatus.RESERVED.value
        if dispatch:
            _set_operation_status(claimed, RefundOperationStatus.SUBMITTED, clock.now_utc())
            session.flush()
        else:
            dispatch = False
    if not dispatch:
        session.rollback()
        persisted = refund_repository.for_id(session, operation_id)
        if persisted is None:
            raise RefundExecutionError("stored refund operation is unavailable")
        current_ticket = refund_repository.ticket_for_operation(session, operation_id)
        return _result(
            persisted,
            ticket_updated=_ticket_matches_operation(persisted, current_ticket),
            provider_called=False,
        )

    # I release every database transaction before calling the payment service.
    provider_result: RefundResult | None = None
    provider_error: Exception | None = None
    try:
        provider_result = provider.create_refund(
            idempotency_key,
            order_reference,
            return_reference,
            amount_minor,
            currency,
        )
    except (
        PaymentRequestNotSentError,
        PaymentRequestInvalidError,
        PaymentIdempotencyConflictError,
        PaymentOutcomeUnknownError,
    ) as error:
        provider_error = error

    with session.begin():
        audit_context = _lock_audit_write_context(session, operation_id)
        if audit_context is None:
            raise RefundExecutionError("stored refund operation is unavailable")
        run, ticket, _proposal, persisted_operation = audit_context
        if provider_error is not None:
            if isinstance(provider_error, (PaymentRequestNotSentError, PaymentRequestInvalidError)):
                _set_operation_status(
                    persisted_operation, RefundOperationStatus.FAILED, clock.now_utc()
                )
            else:
                _set_operation_status(
                    persisted_operation, RefundOperationStatus.UNKNOWN, clock.now_utc()
                )
                _set_operation_status(
                    persisted_operation,
                    RefundOperationStatus.PENDING_RECONCILIATION,
                    clock.now_utc(),
                )
        elif provider_result is not None:
            if provider_result.amount_minor != amount_minor or provider_result.currency != currency:
                _set_operation_status(
                    persisted_operation, RefundOperationStatus.UNKNOWN, clock.now_utc()
                )
                _set_operation_status(
                    persisted_operation,
                    RefundOperationStatus.PENDING_RECONCILIATION,
                    clock.now_utc(),
                )
                provider_result = None
            else:
                persisted_operation.provider_reference = provider_result.provider_reference
                target = {
                    RefundStatus.ACCEPTED: RefundOperationStatus.PROCESSING,
                    RefundStatus.PENDING: RefundOperationStatus.PROCESSING,
                    RefundStatus.CONFIRMED: RefundOperationStatus.SUCCEEDED,
                    RefundStatus.REJECTED: RefundOperationStatus.FAILED,
                }[provider_result.status]
                _set_operation_status(persisted_operation, target, clock.now_utc())
        else:
            raise RefundExecutionError("payment result is unavailable")
        audit_service.add_event(
            session,
            run_id=run.id,
            ticket_id=ticket.id,
            actor="system",
            event_type="refund_provider_result",
            payload={"status": persisted_operation.status},
            created_at=clock.now_utc(),
            lock_context=False,
        )
        session.flush()

    ticket_updated = _update_ticket_for_operation(session, operation_id, clock)
    session.rollback()
    persisted = refund_repository.for_id(session, operation_id)
    if persisted is None:
        raise RefundExecutionError("stored refund operation is unavailable")
    return _result(persisted, ticket_updated=ticket_updated, provider_called=True)


def reconcile_refund_operation(
    session: Session,
    operation_id: UUID,
    provider: PaymentExecutor,
    clock: Clock,
) -> RefundReconciliationResult:
    """Look up a stuck refund before considering the narrowly allowed same-key retry."""
    now = clock.now_utc()
    if now.tzinfo is None:
        raise RefundExecutionError("reconciliation clock must be timezone-aware")

    session.rollback()
    context = _lock_reconciliation_context_with_retry(session, operation_id)
    if context is None:
        return RefundReconciliationResult(None, True, False, False)

    try:
        result = provider.get_refund_by_key(context.key)
    except PaymentLookupNotFoundError:
        if context.status is RefundOperationStatus.SUBMITTED:
            try:
                result = provider.create_refund(
                    context.key,
                    context.order_reference,
                    context.return_reference,
                    context.amount_minor,
                    context.currency,
                )
            except PaymentRequestInvalidError:
                return _persist_reconciliation_result(
                    session,
                    context,
                    None,
                    clock,
                    definite_failure=True,
                    provider_called=True,
                )
            except PaymentRequestNotSentError:
                return _read_reconciliation_result(session, operation_id)
            except (PaymentIdempotencyConflictError, PaymentOutcomeUnknownError):
                return _persist_reconciliation_result(
                    session, context, None, clock, outcome_unknown=True, provider_called=True
                )
            return _persist_reconciliation_result(
                session,
                context,
                result,
                clock,
                mismatch=_provider_result_mismatches(context, result),
                provider_called=True,
            )
        return _persist_missing_provider_record(session, context, clock, now)
    except (PaymentLookupUnavailableError, ProviderClientError):
        # I leave the ledger untouched when lookup could not establish provider state.
        return _read_reconciliation_result(session, operation_id)

    mismatch = (
        result.amount_minor != context.amount_minor
        or result.currency != context.currency
        or (
            context.provider_reference is not None
            and result.provider_reference != context.provider_reference
        )
    )
    return _persist_reconciliation_result(
        session,
        context,
        result,
        clock,
        mismatch=mismatch or _provider_result_mismatches(context, result),
    )


def _lock_reconciliation_context(
    session: Session, operation_id: UUID
) -> _ReconciliationContext | None:
    context = refund_repository.policy_context_for_operation(session, operation_id)
    if context is None:
        return None
    candidate, proposal_candidate, run_candidate, ticket_candidate = context
    if RefundOperationStatus(candidate.status) not in {
        RefundOperationStatus.SUBMITTED,
        RefundOperationStatus.PROCESSING,
        RefundOperationStatus.UNKNOWN,
        RefundOperationStatus.PENDING_RECONCILIATION,
    }:
        return None

    order = approval_repository.get_order(session, candidate.order_id, for_update=True)
    ticket = approval_repository.get_ticket(session, ticket_candidate.id, for_update=True)
    run = approval_repository.get_run(session, run_candidate.id, for_update=True)
    proposal = approval_repository.get_proposal(
        session, proposal_candidate.id, for_update=True
    )
    operation = refund_repository.for_id(session, operation_id, for_update=True)
    if (
        order is None
        or ticket is None
        or run is None
        or proposal is None
        or operation is None
        or ticket.order_id != order.id
        or run.ticket_id != ticket.id
        or proposal.run_id != run.id
        or operation.proposal_id != proposal.id
        or RefundOperationStatus(operation.status)
        not in {
            RefundOperationStatus.SUBMITTED,
            RefundOperationStatus.PROCESSING,
            RefundOperationStatus.UNKNOWN,
            RefundOperationStatus.PENDING_RECONCILIATION,
        }
    ):
        return None
    try:
        category = ComplaintCategory(ticket.category)
    except ValueError:
        return None
    selected = select_primary_policy(
        category,
        order.purchased_at,
        eligibility_repository.list_policy_versions(session),
    )
    payload = proposal.payload
    if (
        selected.policy is None
        or not isinstance(payload, dict)
        or payload.get("policy_version") != selected.policy.version
    ):
        return None
    try:
        params = parse_rule_params(selected.policy.rule_params)
    except ValueError:
        return None
    returned = refund_repository.return_for_id(session, operation.return_id)
    if returned is None or returned.order_id != order.id:
        return None
    return _ReconciliationContext(
        operation_id=operation.id,
        status=RefundOperationStatus(operation.status),
        key=operation.idempotency_key,
        amount_minor=operation.amount_minor,
        currency=operation.currency,
        provider_reference=operation.provider_reference,
        order_reference=order.display_id,
        return_reference=f"RET-{returned.id.hex}",
        reconciliation_started_at=operation.reconciliation_started_at,
        reconciliation_max_age_hours=params.reconciliation_max_age_hours,
    )


def _lock_audit_write_context(
    session: Session, operation_id: UUID
) -> tuple[WorkflowRun, Ticket, ActionProposal, RefundOperation] | None:
    """Lock audit foreign-key parents before locking the operation being audited."""
    candidates = refund_repository.policy_context_for_operation(session, operation_id)
    if candidates is None:
        return None
    operation_candidate, proposal_candidate, run_candidate, ticket_candidate = candidates

    order = approval_repository.get_order(
        session, operation_candidate.order_id, for_update=True
    )
    ticket = approval_repository.get_ticket(
        session, ticket_candidate.id, for_update=True
    )
    run = approval_repository.get_run(session, run_candidate.id, for_update=True)
    proposal = approval_repository.get_proposal(
        session, proposal_candidate.id, for_update=True
    )
    operation = refund_repository.for_id(session, operation_id, for_update=True)
    if (
        order is None
        or ticket is None
        or run is None
        or proposal is None
        or operation is None
        or ticket.order_id != order.id
        or run.ticket_id != ticket.id
        or proposal.run_id != run.id
        or operation.proposal_id != proposal.id
    ):
        return None
    return run, ticket, proposal, operation


def _lock_reconciliation_context_with_retry(
    session: Session, operation_id: UUID
) -> _ReconciliationContext | None:
    for attempt in range(RECONCILIATION_DEADLOCK_RETRIES + 1):
        session.rollback()
        try:
            with session.begin():
                return _lock_reconciliation_context(session, operation_id)
        except OperationalError as error:
            session.rollback()
            if (
                getattr(error.orig, "sqlstate", None) != "40P01"
                or attempt == RECONCILIATION_DEADLOCK_RETRIES
            ):
                raise
    return None


def _persist_missing_provider_record(
    session: Session,
    context: _ReconciliationContext,
    clock: Clock,
    now: datetime,
) -> RefundReconciliationResult:
    session.rollback()
    with session.begin():
        # I take the same parent-to-child locks as the initial reconciliation
        # check before locking the operation, so audit foreign keys cannot
        # deadlock with another worker holding a parent row.
        locked_context = _lock_reconciliation_context(session, context.operation_id)
        if locked_context is None:
            current_operation = refund_repository.for_id(session, context.operation_id)
            return RefundReconciliationResult(current_operation, True, False, False)
        operation = refund_repository.for_id(session, context.operation_id, for_update=True)
        if operation is None:
            return RefundReconciliationResult(None, False, False, False)
        current = RefundOperationStatus(operation.status)
        if current is RefundOperationStatus.PROCESSING:
            _set_operation_status(operation, RefundOperationStatus.UNKNOWN, now)
        if RefundOperationStatus(operation.status) is RefundOperationStatus.UNKNOWN:
            _set_operation_status(operation, RefundOperationStatus.PENDING_RECONCILIATION, now)
        if (
            operation.reconciliation_started_at is None
            and RefundOperationStatus(operation.status)
            is RefundOperationStatus.PENDING_RECONCILIATION
        ):
            operation.reconciliation_started_at = now
            operation.updated_at = now
        session.flush()
    ticket_updated = _update_ticket_for_operation(session, context.operation_id, clock)
    _update_run_for_operation(session, context.operation_id, clock)
    age_result = _apply_reconciliation_age_limit(session, context, clock, clock.now_utc())
    if age_result.escalated:
        return age_result
    return RefundReconciliationResult(
        age_result.operation, ticket_updated, False, age_result.provider_called
    )


def _persist_reconciliation_result(
    session: Session,
    context: _ReconciliationContext,
    result: RefundResult | None,
    clock: Clock,
    *,
    mismatch: bool = False,
    definite_failure: bool = False,
    outcome_unknown: bool = False,
    provider_called: bool = False,
) -> RefundReconciliationResult:
    now = clock.now_utc()
    if now.tzinfo is None:
        raise RefundExecutionError("reconciliation clock must be timezone-aware")
    session.rollback()
    with session.begin():
        audit_context = _lock_audit_write_context(session, context.operation_id)
        if audit_context is None:
            return RefundReconciliationResult(None, False, False, False)
        _run, _ticket, _proposal, operation = audit_context
        current = RefundOperationStatus(operation.status)
        if current not in {
            RefundOperationStatus.SUBMITTED,
            RefundOperationStatus.PROCESSING,
            RefundOperationStatus.UNKNOWN,
            RefundOperationStatus.PENDING_RECONCILIATION,
        }:
            return RefundReconciliationResult(operation, True, False, False)
        if mismatch:
            _move_to_pending_reconciliation(operation, now)
            if not refund_repository.audit_event_exists(
                session, operation.id, "provider_record_mismatch"
            ):
                _write_reconciliation_audit(
                    session, operation, "provider_record_mismatch", now
                )
            session.flush()
        elif definite_failure:
            if current is RefundOperationStatus.UNKNOWN:
                _set_operation_status(
                    operation, RefundOperationStatus.PENDING_RECONCILIATION, now
                )
            _set_operation_status(operation, RefundOperationStatus.FAILED, now)
            _write_reconciliation_audit(session, operation, "provider_rejected", now)
            session.flush()
        elif result is not None:
            target = {
                RefundStatus.ACCEPTED: RefundOperationStatus.PROCESSING,
                RefundStatus.PENDING: RefundOperationStatus.PROCESSING,
                RefundStatus.CONFIRMED: RefundOperationStatus.SUCCEEDED,
                RefundStatus.REJECTED: RefundOperationStatus.FAILED,
            }[result.status]
            if current is RefundOperationStatus.UNKNOWN:
                _set_operation_status(
                    operation, RefundOperationStatus.PENDING_RECONCILIATION, now
                )
            if target is not RefundOperationStatus(operation.status):
                _set_operation_status(operation, target, now)
            operation.provider_reference = result.provider_reference
            if not refund_repository.audit_event_exists(
                session, operation.id, "provider_record_reconciled"
            ):
                _write_reconciliation_audit(
                    session, operation, "provider_record_reconciled", now
                )
            session.flush()
        elif outcome_unknown:
            _move_to_pending_reconciliation(operation, now)
            if not refund_repository.audit_event_exists(
                session, operation.id, "provider_outcome_unknown"
            ):
                _write_reconciliation_audit(
                    session, operation, "provider_outcome_unknown", now
                )
            session.flush()
    if mismatch:
        ticket_updated, escalated = _escalate_reconciliation_ticket(
            session, context.operation_id, clock
        )
        _update_run_for_operation(session, context.operation_id, clock)
    elif definite_failure or (result is not None and result.status is RefundStatus.REJECTED):
        # I persist the failed run and its ticket status together. The refund
        # failure and released reservation were committed above, before this step.
        ticket_updated = _update_run_for_operation(
            session, context.operation_id, clock, update_failed_ticket=True
        )
        escalated = False
    elif result is not None:
        ticket_updated = _update_ticket_for_operation(session, context.operation_id, clock)
        _update_run_for_operation(session, context.operation_id, clock)
        escalated = False
    elif outcome_unknown:
        ticket_updated = _update_ticket_for_operation(session, context.operation_id, clock)
        escalated = False
    else:
        ticket_updated, escalated = False, False
    session.rollback()
    refreshed_operation = refund_repository.for_id(session, context.operation_id)
    return RefundReconciliationResult(
        refreshed_operation, ticket_updated, escalated, provider_called
    )


def _provider_result_mismatches(
    context: _ReconciliationContext, result: RefundResult
) -> bool:
    return (
        result.amount_minor != context.amount_minor
        or result.currency != context.currency
        or (
            context.provider_reference is not None
            and result.provider_reference != context.provider_reference
        )
    )


def _read_reconciliation_result(
    session: Session, operation_id: UUID
) -> RefundReconciliationResult:
    session.rollback()
    operation = refund_repository.for_id(session, operation_id)
    return RefundReconciliationResult(operation, True, False, False)


def _apply_reconciliation_age_limit(
    session: Session,
    context: _ReconciliationContext,
    clock: Clock,
    now: datetime,
) -> RefundReconciliationResult:
    operation = refund_repository.for_id(session, context.operation_id)
    if operation is None or operation.reconciliation_started_at is None:
        return RefundReconciliationResult(operation, True, False, False)
    age = now - operation.reconciliation_started_at
    if age < timedelta(hours=context.reconciliation_max_age_hours):
        return RefundReconciliationResult(operation, True, False, False)
    ticket_updated, escalated = _escalate_reconciliation_ticket(
        session, context.operation_id, clock
    )
    session.rollback()
    return RefundReconciliationResult(
        refund_repository.for_id(session, context.operation_id),
        ticket_updated,
        escalated,
        False,
    )


def _move_to_pending_reconciliation(operation: RefundOperation, now: datetime) -> None:
    current = RefundOperationStatus(operation.status)
    if current in {RefundOperationStatus.SUBMITTED, RefundOperationStatus.PROCESSING}:
        _set_operation_status(operation, RefundOperationStatus.UNKNOWN, now)
        current = RefundOperationStatus.UNKNOWN
    if current is RefundOperationStatus.UNKNOWN:
        _set_operation_status(operation, RefundOperationStatus.PENDING_RECONCILIATION, now)


def _write_reconciliation_audit(
    session: Session,
    operation: RefundOperation,
    event_type: str,
    now: datetime,
) -> None:
    context = refund_repository.policy_context_for_operation(session, operation.id)
    if context is None:
        return
    _operation, _proposal, run, ticket = context
    audit_service.add_event(
        session,
        run_id=run.id,
        ticket_id=ticket.id,
        actor="system",
        event_type=event_type,
        payload={"status": operation.status},
        created_at=now,
        lock_context=False,
    )


def _escalate_reconciliation_ticket(
    session: Session, operation_id: UUID, clock: Clock
) -> tuple[bool, bool]:
    now = clock.now_utc()
    session.rollback()
    with session.begin():
        context = refund_repository.policy_context_for_operation(session, operation_id)
        if context is None:
            return False, False
        operation_candidate, _proposal_candidate, _run_candidate, _ticket_candidate = context
        if operation_candidate.reconciliation_escalated_at is not None:
            return True, False
        audit_context = _lock_audit_write_context(session, operation_id)
        if audit_context is None:
            return False, False
        _run, ticket, _proposal, operation = audit_context
        if operation.reconciliation_escalated_at is not None:
            return True, False
        if RefundOperationStatus(operation.status) not in {
            RefundOperationStatus.PROCESSING,
            RefundOperationStatus.UNKNOWN,
            RefundOperationStatus.PENDING_RECONCILIATION,
        }:
            return False, False
        operation.reconciliation_escalated_at = now
        current_ticket = TicketStatus(ticket.status)
        if current_ticket is TicketStatus.PROCESSING:
            ticket_service.change_ticket_status(
                session, ticket.id, current_ticket, TicketStatus.BEING_CHECKED, now
            )
            current_ticket = TicketStatus.BEING_CHECKED
        if current_ticket is TicketStatus.BEING_CHECKED:
            ticket_service.change_ticket_status(
                session, ticket.id, current_ticket, TicketStatus.ESCALATED, now
            )
        _write_reconciliation_audit(session, operation, "reconciliation_escalated", now)
        session.flush()
    return True, True


def _update_run_for_operation(
    session: Session,
    operation_id: UUID,
    clock: Clock,
    *,
    update_failed_ticket: bool = False,
) -> bool:
    operation = refund_repository.for_id(session, operation_id)
    if operation is None:
        return False
    context = refund_repository.policy_context_for_operation(session, operation_id)
    if context is None:
        return False
    _operation, _proposal, run_candidate, ticket_candidate = context
    target = {
        RefundOperationStatus.PROCESSING: RunStatus.RUNNING,
        RefundOperationStatus.UNKNOWN: RunStatus.AWAITING_RECONCILIATION,
        RefundOperationStatus.PENDING_RECONCILIATION: RunStatus.AWAITING_RECONCILIATION,
        RefundOperationStatus.SUCCEEDED: RunStatus.COMPLETED,
        RefundOperationStatus.FAILED: RunStatus.FAILED,
    }.get(RefundOperationStatus(operation.status))
    if target is None:
        return True
    session.rollback()
    with session.begin():
        run: WorkflowRun | None
        if target is RunStatus.FAILED and update_failed_ticket:
            audit_context = _lock_audit_write_context(session, operation_id)
            if audit_context is None:
                return False
            run, ticket, _proposal, locked_operation = audit_context
            if RefundOperationStatus(locked_operation.status) is not RefundOperationStatus.FAILED:
                return False
        else:
            order = approval_repository.get_order(
                session, ticket_candidate.order_id, for_update=True
            )
            approval_repository.get_ticket(session, ticket_candidate.id, for_update=True)
            run = approval_repository.get_run(session, run_candidate.id, for_update=True)
            approval_repository.get_proposal(session, context[1].id, for_update=True)
            if order is None or run is None:
                return False
        if run is None:
            return False
        current = RunStatus(run.status)
        if current is not target:
            if current not in {RunStatus.AWAITING_RECONCILIATION, RunStatus.RUNNING}:
                return False
            run_service.transition_run(
                session,
                run,
                target,
                clock.now_utc(),
                completed=target is RunStatus.COMPLETED,
            )
        if target is RunStatus.FAILED and update_failed_ticket:
            current_ticket = TicketStatus(ticket.status)
            if current_ticket not in {TicketStatus.FAILED, TicketStatus.ESCALATED}:
                ticket_service.change_ticket_status(
                    session,
                    ticket.id,
                    current_ticket,
                    TicketStatus.FAILED,
                    clock.now_utc(),
                )
    return True


def _set_operation_status(
    operation: RefundOperation, target: RefundOperationStatus, now: datetime
) -> None:
    current = RefundOperationStatus(operation.status)
    operation.status = transition_refund_operation(current, target).value
    operation.updated_at = now
    if (
        target is RefundOperationStatus.UNKNOWN
        and operation.reconciliation_started_at is None
    ):
        operation.reconciliation_started_at = now


def available_balance_minor(paid_amount_minor: int, operations: tuple[RefundOperation, ...]) -> int:
    """Return paid paise less succeeded refunds and every still-reserved operation."""
    succeeded = sum(
        row.amount_minor
        for row in operations
        if row.status == RefundOperationStatus.SUCCEEDED.value
    )
    reserved = sum(
        row.amount_minor
        for row in operations
        if RefundOperationStatus(row.status) in RESERVED_REFUND_STATUSES
    )
    return paid_amount_minor - succeeded - reserved


def _update_ticket_for_operation(session: Session, operation_id: UUID, clock: Clock) -> bool:
    try:
        with session.begin():
            operation = refund_repository.for_id(session, operation_id)
            if operation is None:
                return False
            ticket = session.scalar(
                select(Ticket)
                .join(WorkflowRun, WorkflowRun.ticket_id == Ticket.id)
                .join(ActionProposal, ActionProposal.run_id == WorkflowRun.id)
                .where(ActionProposal.id == operation.proposal_id)
            )
            if ticket is None:
                return False
            target = {
                RefundOperationStatus.PROCESSING: TicketStatus.PROCESSING,
                RefundOperationStatus.SUCCEEDED: TicketStatus.RESOLVED,
                RefundOperationStatus.FAILED: TicketStatus.FAILED,
                RefundOperationStatus.PENDING_RECONCILIATION: TicketStatus.BEING_CHECKED,
            }.get(RefundOperationStatus(operation.status))
            if target is None:
                return True
            current = TicketStatus(ticket.status)
            if (
                current is TicketStatus.ESCALATED
                and RefundOperationStatus(operation.status) is RefundOperationStatus.SUCCEEDED
            ):
                reviewer_id = reviewer_repository.approving_reviewer_for_operation(
                    session, operation_id
                )
                if reviewer_id is None:
                    return False
                reviewer_service.add_refund_confirmation_note_in_transaction(
                    session,
                    ticket.id,
                    operation_id,
                    reviewer_id,
                    clock.now_utc(),
                )
                return True
            if current is TicketStatus.ESCALATED:
                return True
            if current not in {
                TicketStatus.PROCESSING,
                TicketStatus.BEING_CHECKED,
                TicketStatus.RESOLVED,
            }:
                return False
            now = clock.now_utc()
            if current is not target:
                ticket_service.change_ticket_status(
                    session,
                    ticket.id,
                    current,
                    target,
                    now,
                )
            if RefundOperationStatus(operation.status) is RefundOperationStatus.SUCCEEDED:
                message_service.add_refund_confirmation_message_in_transaction(
                    session,
                    ticket.id,
                    operation.id,
                    operation.amount_minor,
                    now,
                )
        return True
    except ticket_service.TicketStatusChangeError:
        session.rollback()
        return False


def retry_succeeded_ticket_updates(session: Session, clock: Clock) -> int:
    """Try each saved success once; one ticket failure never blocks the rest."""
    operation_ids = refund_repository.succeeded_ticket_update_ids(
        session, SUCCEEDED_TICKET_UPDATE_BATCH_SIZE
    )
    session.rollback()
    updated = 0
    for operation_id in operation_ids:
        try:
            if _update_ticket_for_operation(session, operation_id, clock):
                updated += 1
            else:
                logger.warning("succeeded refund ticket update did not apply")
        except Exception:
            session.rollback()
            logger.warning("succeeded refund ticket update failed")
    return updated


def _result(
    operation: RefundOperation, *, ticket_updated: bool, provider_called: bool
) -> RefundExecutionResult:
    status = RefundOperationStatus(operation.status)
    run_status = {
        RefundOperationStatus.RESERVED: RunStatus.RUNNING,
        RefundOperationStatus.SUBMITTED: RunStatus.RUNNING,
        RefundOperationStatus.PROCESSING: RunStatus.RUNNING,
        RefundOperationStatus.SUCCEEDED: RunStatus.COMPLETED,
        RefundOperationStatus.FAILED: RunStatus.FAILED,
        RefundOperationStatus.UNKNOWN: RunStatus.AWAITING_RECONCILIATION,
        RefundOperationStatus.PENDING_RECONCILIATION: RunStatus.AWAITING_RECONCILIATION,
        RefundOperationStatus.CANCELLED: RunStatus.FAILED,
        RefundOperationStatus.CREATED: RunStatus.RUNNING,
    }[status]
    return RefundExecutionResult(operation, run_status, ticket_updated, provider_called)


def _ticket_matches_operation(operation: RefundOperation, ticket: Ticket | None) -> bool:
    expected = {
        RefundOperationStatus.RESERVED: TicketStatus.PROCESSING,
        RefundOperationStatus.SUBMITTED: TicketStatus.PROCESSING,
        RefundOperationStatus.PROCESSING: TicketStatus.PROCESSING,
        RefundOperationStatus.SUCCEEDED: TicketStatus.RESOLVED,
        RefundOperationStatus.FAILED: TicketStatus.FAILED,
        RefundOperationStatus.PENDING_RECONCILIATION: TicketStatus.BEING_CHECKED,
    }.get(RefundOperationStatus(operation.status))
    return ticket is not None and expected is not None and ticket.status == expected.value
