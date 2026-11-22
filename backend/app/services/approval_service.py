"""Review and expire persisted approvals without executing refunds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.models import ActionProposal, Approval, Order, Ticket, WorkflowRun
from app.db.repositories import approval_repository, eligibility_repository
from app.domain.clock import Clock
from app.domain.enums import (
    ApprovalStatus,
    ComplaintCategory,
    EligibilityOutcome,
    ReviewerDecision,
    Role,
    RunStatus,
    TicketStatus,
)
from app.services import audit_service, eligibility_loader, run_service, ticket_service
from app.services.eligibility import evaluate_eligibility
from app.services.eligibility_loader import LoadedEligibilityInput, MultipleReturnsError
from app.services.policy_params import PolicyParameters, parse_rule_params, select_primary_policy
from app.services.proposal_service import ProposalHashMismatchError, proposal_payload_hash


class ApprovalServiceError(RuntimeError):
    """Base class for safe approval-service failures."""

    code = "APPROVAL_INVALID"


class ApprovalNotFoundError(ApprovalServiceError):
    code = "APPROVAL_NOT_FOUND"


class ApprovalForbiddenError(ApprovalServiceError):
    code = "APPROVAL_FORBIDDEN"


class ApprovalAlreadyDecidedError(ApprovalServiceError):
    code = "APPROVAL_ALREADY_DECIDED"


class ApprovalReasonRequiredError(ApprovalServiceError):
    code = "APPROVAL_REASON_REQUIRED"


class ApprovalFactsChangedError(ApprovalServiceError):
    code = "APPROVAL_FACTS_CHANGED"


class ApprovalRunNotResumableError(ApprovalServiceError):
    code = "APPROVAL_RUN_NOT_RESUMABLE"


@dataclass(frozen=True)
class ApprovalDecisionResult:
    approval_id: UUID
    run_id: UUID
    outcome: str
    replacement_approval_id: UUID | None = None
    decision: ReviewerDecision | None = None
    reason: str | None = None


@dataclass(frozen=True)
class StoredApprovalDecision:
    approval_id: UUID
    run_id: UUID
    decision: str


@dataclass(frozen=True)
class _ApprovalFacts:
    approval: Approval
    proposal: ActionProposal
    run: WorkflowRun
    ticket: Ticket
    order: Order
    now: datetime
    policy_parameters: PolicyParameters


def decide_approval(
    session: Session,
    approval_id: UUID,
    reviewer_user_id: UUID,
    decision: ReviewerDecision,
    reason: str | None,
    clock: Clock,
) -> ApprovalDecisionResult:
    """Save one validated reviewer decision; approval never executes a refund."""
    if not isinstance(decision, ReviewerDecision):
        raise ApprovalServiceError("reviewer decision is invalid")
    now = clock.now_utc()
    if now.tzinfo is None:
        raise ApprovalServiceError("approval clock must return a timezone-aware value")

    session.rollback()
    with session.begin():
        reviewer = approval_repository.get_user(session, reviewer_user_id)
        if reviewer is None or reviewer.role != Role.REVIEWER.value:
            raise ApprovalForbiddenError("reviewer role is required")

        candidate = approval_repository.get_approval(session, approval_id)
        if candidate is None:
            raise ApprovalNotFoundError("approval is unavailable")
        candidate_proposal = approval_repository.get_proposal(session, candidate.proposal_id)
        if candidate_proposal is None:
            raise ApprovalNotFoundError("approval is unavailable")
        candidate_run = approval_repository.get_run(session, candidate_proposal.run_id)
        if candidate_run is None:
            raise ApprovalNotFoundError("approval is unavailable")
        candidate_ticket = approval_repository.get_ticket(session, candidate_run.ticket_id)
        if candidate_ticket is None:
            raise ApprovalNotFoundError("approval is unavailable")
        # I lock the order first so approval decisions and refund execution share one order.
        order = approval_repository.get_order(session, candidate_ticket.order_id, for_update=True)
        if order is None:
            raise ApprovalNotFoundError("approval is unavailable")
        ticket = approval_repository.get_ticket(session, candidate_ticket.id, for_update=True)
        run = approval_repository.get_run(session, candidate_run.id, for_update=True)
        proposal = approval_repository.get_proposal(session, candidate_proposal.id, for_update=True)
        approval = approval_repository.get_approval(session, approval_id, for_update=True)
        if (
            ticket is None
            or run is None
            or proposal is None
            or approval is None
            or approval.proposal_id != proposal.id
            or proposal.run_id != run.id
            or run.ticket_id != ticket.id
            or ticket.order_id != order.id
        ):
            raise ApprovalNotFoundError("approval is unavailable")
        owner_user_id = approval_repository.get_customer_user_id(session, ticket.customer_id)
        if owner_user_id is None or reviewer_user_id == owner_user_id:
            raise ApprovalForbiddenError("reviewer cannot decide the ticket owner's approval")

        if _status_or_none(approval.status) is not ApprovalStatus.PENDING:
            raise ApprovalAlreadyDecidedError("approval is no longer pending")

        facts = _verify_approval_facts(session, approval, proposal, run, ticket, order, now)
        expired = now >= approval.expires_at
        normalized_reason = reason.strip() if reason is not None else None

        if expired:
            return _reissue_expired_approval(session, facts, now)

        if decision is ReviewerDecision.REJECT and not normalized_reason:
            raise ApprovalReasonRequiredError("rejection requires a reason")

        approval.reviewer_id = reviewer_user_id
        approval.decision = decision.value
        approval.reason = normalized_reason or None
        approval.decided_at = now
        approval.updated_at = now
        if decision is ReviewerDecision.APPROVE:
            _set_approval_status(approval, ApprovalStatus.APPROVED)
            _set_proposal_status(proposal, ApprovalStatus.APPROVED)
            audit_service.add_event(
                session,
                run_id=run.id,
                event_type="approval_decided",
                actor="reviewer",
                payload={"decision": decision.value, "status": approval.status},
                created_at=now,
            )
            return ApprovalDecisionResult(
                approval.id,
                run.id,
                outcome="approved",
                decision=decision,
                reason=approval.reason,
            )

        _set_approval_status(approval, ApprovalStatus.REJECTED)
        _set_proposal_status(proposal, ApprovalStatus.REJECTED)
        ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.AWAITING_REVIEW,
            TicketStatus.NOT_APPROVED,
            now,
        )
        run_service.transition_run(
            session,
            run,
            RunStatus.COMPLETED,
            now,
            completed=True,
        )
        audit_service.add_event(
            session,
            run_id=run.id,
            event_type="approval_decided",
            actor="reviewer",
            payload={"decision": decision.value, "status": approval.status},
            created_at=now,
        )
        return ApprovalDecisionResult(
            approval.id,
            run.id,
            outcome="rejected",
            decision=decision,
            reason=approval.reason,
        )


def stored_approved_decision(session: Session, approval_id: UUID) -> StoredApprovalDecision:
    """Build resume data only from an approved database row, never a request body."""
    approval = approval_repository.get_approval(session, approval_id)
    if (
        approval is None
        or _status_or_none(approval.status) is not ApprovalStatus.APPROVED
        or approval.decision != ReviewerDecision.APPROVE.value
    ):
        raise ApprovalRunNotResumableError("stored approval is not approved")
    proposal = approval_repository.get_proposal(session, approval.proposal_id)
    if proposal is None:
        raise ApprovalRunNotResumableError("stored approval is unavailable")
    return StoredApprovalDecision(approval.id, proposal.run_id, approval.decision)


def expire_due_approvals(session: Session, clock: Clock, limit: int = 100) -> int:
    """Reissue expired, still-valid approvals once; leave unrelated records untouched."""
    now = clock.now_utc()
    if now.tzinfo is None:
        raise ApprovalServiceError("approval clock must return a timezone-aware value")
    session.rollback()
    approval_ids = approval_repository.expired_pending_ids(session, now, limit)
    session.rollback()
    expired = 0
    for approval_id in approval_ids:
        try:
            if _expire_one_approval(session, approval_id, now):
                expired += 1
        except (ApprovalServiceError, ProposalHashMismatchError, ValueError):
            session.rollback()
            continue
    return expired


def _expire_one_approval(session: Session, approval_id: UUID, now: datetime) -> bool:
    session.rollback()
    with session.begin():
        candidate = approval_repository.get_approval(session, approval_id)
        if candidate is None:
            return False
        proposal_candidate = approval_repository.get_proposal(session, candidate.proposal_id)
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
            return False
        order = approval_repository.get_order(
            session, ticket_candidate.order_id, for_update=True
        )
        ticket = approval_repository.get_ticket(session, ticket_candidate.id, for_update=True)
        run = approval_repository.get_run(session, run_candidate.id, for_update=True)
        proposal = approval_repository.get_proposal(
            session, proposal_candidate.id, for_update=True
        )
        approval = approval_repository.get_approval(session, approval_id, for_update=True)
        if (
            order is None
            or ticket is None
            or run is None
            or proposal is None
            or approval is None
            or approval.proposal_id != proposal.id
            or proposal.run_id != run.id
            or run.ticket_id != ticket.id
            or ticket.order_id != order.id
            or _status_or_none(approval.status) is not ApprovalStatus.PENDING
            or now < approval.expires_at
        ):
            return False
        facts = _verify_approval_facts(
            session, approval, proposal, run, ticket, order, now
        )
        _reissue_expired_approval(session, facts, now)
    return True


def _reissue_expired_approval(
    session: Session, facts: _ApprovalFacts, now: datetime
) -> ApprovalDecisionResult:
    approval = facts.approval
    _set_approval_status(approval, ApprovalStatus.EXPIRED)
    approval.updated_at = now
    session.flush()
    replacement = Approval(
        proposal_id=facts.proposal.id,
        status=ApprovalStatus.PENDING.value,
        expires_at=now + timedelta(hours=facts.policy_parameters.approval_expiry_hours),
        created_at=now,
        updated_at=now,
    )
    session.add(replacement)
    session.flush()
    audit_service.add_event(
        session,
        run_id=facts.run.id,
        event_type="approval_decided",
        actor="system",
        payload={"decision": "expired", "status": approval.status},
        created_at=now,
    )
    return ApprovalDecisionResult(
        approval_id=approval.id,
        run_id=facts.run.id,
        outcome="expired_reissued",
        replacement_approval_id=replacement.id,
    )


def _verify_approval_facts(
    session: Session,
    approval: Approval,
    proposal: ActionProposal,
    run: WorkflowRun,
    ticket: Ticket,
    order: Order,
    now: datetime,
    *,
    expected_run_status: RunStatus = RunStatus.WAITING_FOR_APPROVAL,
    expected_proposal_status: ApprovalStatus = ApprovalStatus.PENDING,
    expected_ticket_status: TicketStatus = TicketStatus.AWAITING_REVIEW,
    excluded_refund_operation_id: UUID | None = None,
) -> _ApprovalFacts:
    if (
        run.ticket_id != ticket.id
        or RunStatus(run.status) is not expected_run_status
        or ticket.order_id != order.id
        or ticket.status != expected_ticket_status.value
        or proposal.status != expected_proposal_status.value
    ):
        raise ApprovalFactsChangedError("ticket is no longer awaiting review")
    payload = proposal.payload
    raw_amount = payload.get("amount_minor") if isinstance(payload, dict) else None
    raw_currency = payload.get("currency") if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or proposal_payload_hash(payload) != proposal.payload_hash
        or not isinstance(payload.get("order_id"), str)
        or payload.get("order_id") != str(order.id)
        or payload.get("action_type") != proposal.action_type
        or payload.get("action_type") != "request_refund_approval"
        or isinstance(raw_amount, bool)
        or not isinstance(raw_amount, int)
        or raw_amount != proposal.amount_minor
        or not isinstance(raw_currency, str)
        or raw_currency != proposal.currency
        or proposal.currency != order.currency
    ):
        raise ProposalHashMismatchError("saved proposal no longer matches its payload")

    try:
        category = ComplaintCategory(ticket.category)
    except ValueError as error:
        raise ApprovalFactsChangedError("ticket category is invalid") from error
    policy_lookup = select_primary_policy(
        category,
        order.purchased_at,
        eligibility_repository.list_policy_versions(session),
    )
    if (
        policy_lookup.policy is None
        or payload.get("policy_version") != policy_lookup.policy.version
    ):
        raise ApprovalFactsChangedError("the selected policy no longer matches")
    parameters = parse_rule_params(policy_lookup.policy.rule_params)

    try:
        loaded = eligibility_loader.load_eligibility_input(
            session,
            ticket.display_id,
            ticket.customer_id,
            excluded_refund_operation_id=excluded_refund_operation_id,
        )
    except (MultipleReturnsError, ValueError) as error:
        raise ApprovalFactsChangedError("current eligibility facts are unavailable") from error
    if not isinstance(loaded, LoadedEligibilityInput):
        raise ApprovalFactsChangedError("eligibility facts are unavailable")
    result = evaluate_eligibility(loaded.facts, loaded.policies, now=now)
    if (
        result.outcome is not EligibilityOutcome.ELIGIBLE
        or result.amount_paise != proposal.amount_minor
        or result.amount_paise != payload.get("amount_minor")
    ):
        raise ApprovalFactsChangedError("current return, inspection, or balance facts changed")
    return _ApprovalFacts(approval, proposal, run, ticket, order, now, parameters)


def revalidate_approved_refund_for_execution(
    session: Session,
    approval: Approval,
    proposal: ActionProposal,
    run: WorkflowRun,
    ticket: Ticket,
    locked_order: Order,
    now: datetime,
    *,
    excluded_refund_operation_id: UUID | None = None,
) -> _ApprovalFacts:
    """Reuse approval's current-facts check while the caller holds the order lock."""
    if (
        approval.status != ApprovalStatus.APPROVED.value
        or approval.decision != ReviewerDecision.APPROVE.value
        or approval.reviewer_id is None
        or now >= approval.expires_at
    ):
        raise ApprovalFactsChangedError("stored approval is not valid for execution")
    reviewer = approval_repository.get_user(session, approval.reviewer_id)
    owner_user_id = approval_repository.get_customer_user_id(session, ticket.customer_id)
    if (
        reviewer is None
        or reviewer.role != Role.REVIEWER.value
        or owner_user_id is None
        or reviewer.id == owner_user_id
    ):
        raise ApprovalForbiddenError("stored reviewer is no longer eligible")
    expected_run_status = RunStatus.RUNNING
    expected_ticket_status = TicketStatus.AWAITING_REVIEW
    if excluded_refund_operation_id is not None:
        try:
            expected_run_status = RunStatus(run.status)
            expected_ticket_status = TicketStatus(ticket.status)
        except ValueError as error:
            raise ApprovalFactsChangedError("saved execution status is invalid") from error
        if expected_run_status not in {
            RunStatus.RUNNING,
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.AWAITING_RECONCILIATION,
        } or expected_ticket_status not in {
            TicketStatus.PROCESSING,
            TicketStatus.BEING_CHECKED,
            TicketStatus.RESOLVED,
            TicketStatus.FAILED,
        }:
            raise ApprovalFactsChangedError("saved execution is no longer resumable")
    return _verify_approval_facts(
        session,
        approval,
        proposal,
        run,
        ticket,
        locked_order,
        now,
        expected_run_status=expected_run_status,
        expected_proposal_status=ApprovalStatus.APPROVED,
        expected_ticket_status=expected_ticket_status,
        excluded_refund_operation_id=excluded_refund_operation_id,
    )


def _status_or_none(value: str) -> ApprovalStatus | None:
    try:
        return ApprovalStatus(value)
    except ValueError:
        return None


def _set_approval_status(approval: Approval, status: ApprovalStatus) -> None:
    approval.status = status.value


def _set_proposal_status(proposal: ActionProposal, status: ApprovalStatus) -> None:
    proposal.status = status.value
