"""Reserve and execute one reviewer-approved refund safely."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.errors import (
    PaymentIdempotencyConflictError,
    PaymentOutcomeUnknownError,
    PaymentRequestInvalidError,
    PaymentRequestNotSentError,
)
from app.clients.models import RefundResult, RefundStatus
from app.db.models.models import (
    ActionProposal,
    AuditEvent,
    RefundOperation,
    Return,
    Ticket,
    WorkflowRun,
)
from app.db.repositories import approval_repository, refund_repository
from app.domain.clock import Clock
from app.domain.enums import (
    RefundOperationStatus,
    RunStatus,
    TicketStatus,
)
from app.domain.state_machines import (
    RESERVED_REFUND_STATUSES,
    transition_refund_operation,
)
from app.services import approval_service, ticket_service


class PaymentExecutor(Protocol):
    def create_refund(
        self,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> RefundResult: ...


@dataclass(frozen=True)
class RefundExecutionResult:
    operation: RefundOperation
    run_status: RunStatus
    ticket_updated: bool
    provider_called: bool


class RefundExecutionError(RuntimeError):
    """A safe execution error without provider details."""

    reason_code = "REFUND_EXECUTION_INVALID"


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
        run_id = run.id
        ticket_id = ticket.id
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
        persisted_operation = refund_repository.for_id(session, operation_id, for_update=True)
        if persisted_operation is None:
            raise RefundExecutionError("stored refund operation is unavailable")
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
        session.add(
            AuditEvent(
                run_id=run_id,
                ticket_id=ticket_id,
                actor="system",
                event_type="refund_provider_result",
                redacted_payload={"status": persisted_operation.status},
                created_at=clock.now_utc(),
            )
        )
        session.flush()

    ticket_updated = _update_ticket_for_operation(session, operation_id, clock)
    session.rollback()
    persisted = refund_repository.for_id(session, operation_id)
    if persisted is None:
        raise RefundExecutionError("stored refund operation is unavailable")
    return _result(persisted, ticket_updated=ticket_updated, provider_called=True)


def _set_operation_status(
    operation: RefundOperation, target: RefundOperationStatus, now: datetime
) -> None:
    current = RefundOperationStatus(operation.status)
    operation.status = transition_refund_operation(current, target).value
    operation.updated_at = now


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
                RefundOperationStatus.SUCCEEDED: TicketStatus.RESOLVED,
                RefundOperationStatus.FAILED: TicketStatus.FAILED,
                RefundOperationStatus.PENDING_RECONCILIATION: TicketStatus.BEING_CHECKED,
            }.get(RefundOperationStatus(operation.status))
            if target is None:
                return True
            ticket_service.change_ticket_status(
                session,
                ticket.id,
                TicketStatus.PROCESSING,
                target,
                clock.now_utc(),
            )
        return True
    except ticket_service.TicketStatusChangeError:
        session.rollback()
        return False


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
