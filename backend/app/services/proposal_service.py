"""Persist one code-validated proposal and its pending approval atomically."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import cast
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agents.schemas import DraftProposal, ProposalAction
from app.db.models.models import ActionProposal, Approval
from app.db.repositories import approval_repository, eligibility_repository, proposal_repository
from app.domain.clock import Clock, business_date_from_utc
from app.domain.enums import (
    ApprovalStatus,
    ComplaintCategory,
    EligibilityOutcome,
    RunStatus,
    TicketStatus,
)
from app.services import audit_service, ticket_service
from app.services.ownership import order_for_customer_context, ticket_for_customer_context
from app.services.policy_params import parse_rule_params, select_primary_policy
from app.workflows.state import WorkflowState


class ProposalSaveError(RuntimeError):
    """A proposal cannot be safely persisted for the supplied verified run."""

    code = "PROPOSAL_SAVE_FAILED"


class ProposalHashMismatchError(ProposalSaveError):
    """A run already has a proposal that does not match its validated draft."""

    code = "PROPOSAL_HASH_MISMATCH"


@dataclass(frozen=True)
class SavedProposal:
    proposal_id: UUID
    approval_id: UUID
    payload_hash: str
    replayed: bool


def proposal_payload_hash(payload: Mapping[str, object]) -> str:
    """Hash canonical JSON so key ordering or whitespace cannot change identity."""
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def save_validated_proposal(
    session: Session,
    state: WorkflowState,
    clock: Clock,
) -> SavedProposal:
    """Save a proposal and pending approval once, before the approval interrupt."""
    context = _context(state)
    session.rollback()
    with session.begin():
        run_candidate = proposal_repository.workflow_run(session, context.run_id)
        if run_candidate is None or run_candidate.ticket_id != context.ticket_id:
            raise ProposalSaveError("workflow run does not match the proposal context")
        ticket = ticket_for_customer_context(
            session, context.customer_id, context.ticket_id, context.order_id
        )
        order = order_for_customer_context(
            session, context.customer_id, context.order_id, context.ticket_id
        )
        locked_order = approval_repository.get_order(session, order.id, for_update=True)
        locked_ticket = approval_repository.get_ticket(session, ticket.id, for_update=True)
        run = proposal_repository.lock_workflow_run(session, context.run_id)
        if (
            locked_order is None
            or locked_ticket is None
            or run is None
            or run.ticket_id != locked_ticket.id
            or locked_ticket.order_id != locked_order.id
        ):
            raise ProposalSaveError("workflow run does not match the proposal context")
        ticket, order = locked_ticket, locked_order
        if RunStatus(run.status) not in {RunStatus.RUNNING, RunStatus.WAITING_FOR_APPROVAL}:
            raise ProposalSaveError("workflow run is not in a proposal-save state")
        if ticket.category != context.category.value:
            raise ProposalSaveError("proposal category does not match the owned ticket")
        if business_date_from_utc(order.purchased_at).isoformat() != context.policy_date:
            raise ProposalSaveError("proposal policy date does not match the order")

        policy_lookup = select_primary_policy(
            context.category,
            order.purchased_at,
            eligibility_repository.list_policy_versions(session),
        )
        if policy_lookup.policy is None:
            raise ProposalSaveError("the applicable proposal policy is unavailable")
        policy = policy_lookup.policy
        policy_parameters = parse_rule_params(policy.rule_params)

        payload = _payload(
            context,
            state,
            policy_version=policy.version,
            currency=policy_parameters.currency,
        )
        payload_hash = proposal_payload_hash(payload)

        existing = proposal_repository.proposals_for_run(session, context.run_id)
        if len(existing) > 1:
            raise ProposalSaveError("workflow run has multiple proposal rows")
        if existing:
            proposal = existing[0]
            approval = proposal_repository.latest_approval_for_proposal(session, proposal.id)
            if approval is None:
                raise ProposalSaveError("saved proposal has no approval row")
            if not _matches_existing(proposal, payload, payload_hash, context):
                raise ProposalHashMismatchError(
                    "saved proposal does not match this workflow replay"
                )
            return SavedProposal(proposal.id, approval.id, payload_hash, replayed=True)

        if RunStatus(run.status) is not RunStatus.RUNNING:
            raise ProposalSaveError("a new proposal requires a running workflow")
        now = clock.now_utc()
        if now.tzinfo is None:
            raise ProposalSaveError("proposal clock must return a timezone-aware value")
        proposal = ActionProposal(
            run_id=context.run_id,
            action_type=cast(str, payload["action_type"]),
            payload=payload,
            payload_hash=payload_hash,
            status="pending",
            amount_minor=context.amount_minor,
            currency=policy_parameters.currency,
            created_at=now,
            updated_at=now,
        )
        session.add(proposal)
        session.flush()

        approval = Approval(
            proposal_id=proposal.id,
            status=ApprovalStatus.PENDING.value,
            expires_at=now + timedelta(hours=policy_parameters.approval_expiry_hours),
            created_at=now,
            updated_at=now,
        )
        session.add(approval)
        session.flush()

        # I move the ticket only after its pending approval exists in this transaction.
        ticket_service.change_ticket_status(
            session,
            ticket.id,
            TicketStatus.INVESTIGATING,
            TicketStatus.AWAITING_REVIEW,
            now,
        )
        audit_service.add_event(
            session,
            run_id=run.id,
            event_type="proposal_saved",
            actor="system",
            payload={"status": "pending"},
            created_at=now,
        )
        return SavedProposal(proposal.id, approval.id, payload_hash, replayed=False)


@dataclass(frozen=True)
class _ProposalContext:
    run_id: UUID
    customer_id: UUID
    ticket_id: UUID
    order_id: UUID
    category: ComplaintCategory
    policy_date: str
    amount_minor: int
    draft: DraftProposal


def _context(state: WorkflowState) -> _ProposalContext:
    try:
        if state.get("eligibility_outcome") is not EligibilityOutcome.ELIGIBLE:
            raise ProposalSaveError("only an eligible workflow can save a proposal")
        raw_amount = state.get("computed_amount_paise")
        if isinstance(raw_amount, bool) or not isinstance(raw_amount, int) or raw_amount <= 0:
            raise ProposalSaveError("proposal amount is missing or invalid")
        draft_value = state.get("proposal_draft")
        if not isinstance(draft_value, dict):
            raise ProposalSaveError("validated proposal draft is missing")
        draft = DraftProposal.model_validate_json(json.dumps(draft_value, allow_nan=False))
        if draft.action is not ProposalAction.REQUEST_REFUND_APPROVAL:
            raise ProposalSaveError("eligible draft action is not a refund proposal")
        if not draft.policy_refs:
            raise ProposalSaveError("proposal must include policy citations")
        category = ComplaintCategory(state["complaint_category"])
        if category is ComplaintCategory.ORDER_STATUS:
            raise ProposalSaveError("order-status tickets cannot save refund proposals")
        return _ProposalContext(
            run_id=UUID(state["run_id"]),
            customer_id=UUID(state["customer_id"]),
            ticket_id=UUID(state["ticket_id"]),
            order_id=UUID(state["order_id"]),
            category=category,
            policy_date=state["policy_date"],
            amount_minor=raw_amount,
            draft=draft,
        )
    except (KeyError, TypeError, ValueError, ValidationError) as error:
        raise ProposalSaveError("proposal workflow context is invalid") from error


def _payload(
    context: _ProposalContext,
    state: WorkflowState,
    *,
    policy_version: str,
    currency: str,
) -> dict[str, object]:
    available_policy_refs = {
        _policy_reference(item)
        for item in state.get("policy_references", [])
        if isinstance(item, dict)
    }
    requested_policy_refs = set(context.draft.policy_refs)
    if not requested_policy_refs.issubset(available_policy_refs):
        raise ProposalSaveError("proposal contains an unverified policy citation")
    available_evidence_refs = {
        value
        for value in state.get("evidence_references", [])
        if isinstance(value, str)
    }
    if not set(context.draft.evidence_refs).issubset(available_evidence_refs):
        raise ProposalSaveError("proposal contains an unverified evidence citation")
    return {
        "action_type": context.draft.action.value,
        "amount_minor": context.amount_minor,
        "currency": currency,
        "evidence_refs": sorted(context.draft.evidence_refs),
        "missing_information": sorted(context.draft.missing_information),
        "order_id": str(context.order_id),
        "policy_refs": sorted(context.draft.policy_refs),
        "policy_version": policy_version,
        "reason": context.draft.reason,
    }


def _policy_reference(value: dict[str, object]) -> str:
    parts = (value.get("document"), value.get("version"), value.get("section"))
    if not all(isinstance(part, str) and part for part in parts):
        return ""
    return ":".join(cast(tuple[str, str, str], parts))


def _matches_existing(
    proposal: ActionProposal,
    expected_payload: dict[str, object],
    expected_hash: str,
    context: _ProposalContext,
) -> bool:
    try:
        return (
            proposal.payload == expected_payload
            and proposal.payload_hash == expected_hash
            and proposal_payload_hash(proposal.payload) == proposal.payload_hash
            and proposal.action_type == cast(str, expected_payload["action_type"])
            and proposal.amount_minor == context.amount_minor
            and proposal.currency == cast(str, expected_payload["currency"])
        )
    except (TypeError, ValueError):
        return False
