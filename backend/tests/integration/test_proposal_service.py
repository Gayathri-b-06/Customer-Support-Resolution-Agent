"""Guarded PostgreSQL tests for immutable, replay-safe proposal saving."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.schemas import DraftProposal, ProposalAction
from app.db.models.models import (
    ActionProposal,
    Approval,
    AuditEvent,
    Customer,
    Order,
    PolicyChunk,
    PolicyDocument,
    Ticket,
    User,
)
from app.db.repositories import eligibility_repository
from app.domain.clock import FixedClock
from app.domain.enums import ComplaintCategory, EligibilityOutcome, TicketStatus
from app.services import audit_service, run_service, ticket_service
from app.services.policy_params import select_primary_policy
from app.services.proposal_service import (
    ProposalHashMismatchError,
    proposal_payload_hash,
    save_validated_proposal,
)
from app.workflows.state import WorkflowState
from scripts.ingest_policies import ingest_policies_with_embeddings
from scripts.seed_data import seed_data
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration
NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)


@pytest.fixture(scope="module")
def proposal_service_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    ingest_policies_with_embeddings(migration_control.engine, None)
    yield migration_control
    migration_control.downgrade()


def _eligible_run(
    engine: Engine, display_id: str = "TKT-102"
) -> tuple[UUID, WorkflowState, str]:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == display_id))
        assert ticket is not None
        customer = session.get(Customer, ticket.customer_id)
        assert customer is not None
        user = session.get(User, customer.user_id)
        assert user is not None
        customer_id = customer.id
        user_id = user.id
        run, _locked_ticket, _created = run_service.create_or_get_active_run(
            session, customer_id, ticket.display_id, uuid4(), NOW
        )
        context_id = run.id

    with Session(engine) as session:
        ticket, state = run_service.owned_ticket_context(
            session, customer_id, user_id, display_id, context_id
        )
        order_id = UUID(state["order_id"])
        order = session.get(Order, order_id)
        assert order is not None
        policies = eligibility_repository.list_policy_versions(session)
        selection = select_primary_policy(
            ComplaintCategory(ticket.category), order.purchased_at, policies
        )
        assert selection.policy is not None
        document = session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.document_key == selection.policy.document_key,
                PolicyDocument.version == selection.policy.version,
            )
        )
        assert document is not None
        chunk = session.scalar(
            select(PolicyChunk)
            .where(PolicyChunk.document_id == document.id)
            .order_by(PolicyChunk.section_ref)
            .limit(1)
        )
        assert chunk is not None
        policy_ref = f"{document.document_key}:{document.version}:{chunk.section_ref}"
        state.update(
            {
                "eligibility_outcome": EligibilityOutcome.ELIGIBLE,
                "computed_amount_paise": 249900,
                "policy_references": [
                    {
                        "document": document.document_key,
                        "version": document.version,
                        "section": chunk.section_ref,
                        "content": chunk.content,
                    }
                ],
                "evidence_references": [],
                "proposal_draft": DraftProposal(
                    action=ProposalAction.REQUEST_REFUND_APPROVAL,
                    reason="The verified policy permits proposing this amount.",
                    evidence_refs=(),
                    policy_refs=(policy_ref,),
                    missing_information=(),
                ).model_dump(mode="json"),
            }
        )
        return ticket.id, state, policy_ref


def test_save_is_immutable_hashed_replay_safe_and_atomic(
    proposal_service_database: MigrationControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control = proposal_service_database
    ticket_id, state, _policy_ref = _eligible_run(control.engine)

    with Session(control.engine) as session:
        saved = save_validated_proposal(session, state, CLOCK)
    with Session(control.engine) as session:
        replay = save_validated_proposal(session, state, CLOCK)
    assert replay.replayed is True
    assert replay.proposal_id == saved.proposal_id
    assert replay.approval_id == saved.approval_id

    with Session(control.engine) as session:
        proposal = session.get(ActionProposal, saved.proposal_id)
        approval = session.get(Approval, saved.approval_id)
        ticket = session.get(Ticket, ticket_id)
        proposal_count = session.scalar(select(func.count()).select_from(ActionProposal))
        approval_count = session.scalar(select(func.count()).select_from(Approval))
    assert proposal is not None and approval is not None and ticket is not None
    assert ticket.status == TicketStatus.AWAITING_REVIEW.value
    assert approval.status == "pending"
    assert approval.expires_at == NOW + timedelta(hours=24)
    assert proposal.payload["order_id"] == state["order_id"]
    policy_refs = proposal.payload["policy_refs"]
    assert isinstance(policy_refs, list) and policy_refs
    assert cast(str, proposal.payload["policy_version"]) == policy_refs[0].split(":")[1]
    assert proposal.payload["amount_minor"] == 249900
    assert "expires_at" not in proposal.payload
    assert proposal.payload_hash == proposal_payload_hash(proposal.payload)
    assert proposal_count == 1 and approval_count == 1

    mismatched_state = cast(WorkflowState, dict(state))
    draft_value = state.get("proposal_draft")
    assert isinstance(draft_value, dict)
    mismatched_draft = dict(draft_value)
    mismatched_draft["reason"] = "Changed replay payload."
    mismatched_state["proposal_draft"] = mismatched_draft
    with pytest.raises(ProposalHashMismatchError):
        with Session(control.engine) as session:
            save_validated_proposal(session, mismatched_state, CLOCK)
    with Session(control.engine) as session:
        assert session.scalar(select(func.count()).select_from(ActionProposal)) == 1
        assert session.scalar(select(func.count()).select_from(Approval)) == 1
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 1

    with pytest.raises(IntegrityError):
        with Session(control.engine) as session, session.begin():
            duplicate = Approval(
                proposal_id=saved.proposal_id,
                status="pending",
                expires_at=NOW + timedelta(hours=24),
                created_at=NOW,
                updated_at=NOW,
            )
            session.add(duplicate)
            session.flush()

    # A ticket transition failure rolls the proposal and approval back together.
    next_ticket_id, next_state, _ = _eligible_run(control.engine, "TKT-117")

    def fail_transition(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic transition failure")

    monkeypatch.setattr(ticket_service, "change_ticket_status", fail_transition)
    with pytest.raises(RuntimeError, match="synthetic transition failure"):
        with Session(control.engine) as session:
            save_validated_proposal(session, next_state, CLOCK)
    with Session(control.engine) as session:
        assert session.scalar(select(func.count()).select_from(ActionProposal)) == 1
        assert session.scalar(select(func.count()).select_from(Approval)) == 1
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 1
        next_ticket = session.get(Ticket, next_ticket_id)
        assert next_ticket is not None
        assert next_ticket.status == TicketStatus.INVESTIGATING.value

    monkeypatch.undo()
    audit_ticket_id, audit_state, _ = _eligible_run(control.engine, "TKT-116")

    def fail_audit(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic audit insert failure")

    monkeypatch.setattr(audit_service, "add_event", fail_audit)
    with pytest.raises(RuntimeError, match="synthetic audit insert failure"):
        with Session(control.engine) as session:
            save_validated_proposal(session, audit_state, CLOCK)
    with Session(control.engine) as session:
        assert session.scalar(select(func.count()).select_from(ActionProposal)) == 1
        assert session.scalar(select(func.count()).select_from(Approval)) == 1
        unchanged_ticket = session.get(Ticket, audit_ticket_id)
        assert unchanged_ticket is not None
        assert unchanged_ticket.status == TicketStatus.INVESTIGATING.value
