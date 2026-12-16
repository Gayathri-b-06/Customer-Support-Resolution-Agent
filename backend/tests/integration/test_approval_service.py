"""Guarded PostgreSQL checks for stored reviewer decisions and approval resume."""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from langgraph.types import Command
from pydantic import SecretStr
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.agents.llm_client import LLMClient, PerRunBudget
from app.agents.schemas import DraftProposal, ProposalAction
from app.clients.embedding_client import EmbeddingProvider
from app.config import Settings
from app.db.models.models import (
    ActionProposal,
    Approval,
    Customer,
    Order,
    PolicyChunk,
    PolicyDocument,
    RefundOperation,
    Return,
    Ticket,
    User,
    WorkflowRun,
)
from app.db.repositories import eligibility_repository
from app.domain.clock import FixedClock
from app.domain.enums import (
    ApprovalStatus,
    ComplaintCategory,
    EligibilityOutcome,
    ReviewerDecision,
    Role,
    RunStatus,
    TicketStatus,
)
from app.services import approval_service, run_service, ticket_service
from app.services.eligibility import EligibilityResult, evaluate_eligibility
from app.services.eligibility_loader import LoadedEligibilityInput, load_eligibility_input
from app.services.approval_service import (
    ApprovalAlreadyDecidedError,
    ApprovalFactsChangedError,
    ApprovalForbiddenError,
    ApprovalReasonRequiredError,
    decide_approval,
)
from app.services.policy_params import select_primary_policy
from app.services.proposal_service import (
    ProposalHashMismatchError,
    proposal_payload_hash,
    save_validated_proposal,
)
from app.workflows.graph import WorkflowHandler, WorkflowStepLimitExceeded
from app.workflows.production import WorkflowShippingClient, _build_handlers
from app.workflows.nodes.wait_for_approval import wait_for_approval
from app.workflows.runner import PostgresWorkflowExecutor, WorkflowRunner
from app.workflows.state import WorkflowState
from scripts.ingest_policies import ingest_policies_with_embeddings
from scripts.seed_data import seed_data
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration
NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)


@pytest.fixture(scope="module")
def approval_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    ingest_policies_with_embeddings(migration_control.engine, None)
    yield migration_control
    migration_control.downgrade()


def _pending_approval(
    engine: Engine,
    *,
    order_display_id: str = "ORD102",
    amount_minor: int = 249900,
) -> tuple[UUID, UUID, UUID, UUID, UUID]:
    """Create one synthetic eligible ticket/proposal using seeded order facts."""
    run_id = uuid4()
    ticket_id = uuid4()
    with Session(engine) as session, session.begin():
        order = session.scalar(select(Order).where(Order.display_id == order_display_id))
        assert order is not None
        customer = session.get(Customer, order.customer_id)
        assert customer is not None
        owner = session.get(User, customer.user_id)
        assert owner is not None
        ticket = Ticket(
            id=ticket_id,
            display_id=f"TKT-P32-{uuid4().hex}",
            customer_id=customer.id,
            order_id=order.id,
            category=ComplaintCategory.REFUND_REQUEST.value,
            status=TicketStatus.INVESTIGATING.value,
            summary="Synthetic approval-service case",
            created_at=NOW,
            updated_at=NOW,
        )
        run = WorkflowRun(
            id=run_id,
            ticket_id=ticket_id,
            thread_id=str(run_id),
            status=RunStatus.RUNNING.value,
            metrics={},
            started_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add_all([ticket, run])
        session.flush()
        customer_id = customer.id
        owner_id = owner.id
        order_id = order.id
        ticket_display_id = ticket.display_id

    with Session(engine) as session:
        ticket, state = run_service.owned_ticket_context(
            session, customer_id, owner_id, ticket_display_id, run_id
        )
        order = session.get(Order, order_id)
        assert order is not None
        policy = select_primary_policy(
            ComplaintCategory(ticket.category),
            order.purchased_at,
            eligibility_repository.list_policy_versions(session),
        ).policy
        assert policy is not None
        document = session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.document_key == policy.document_key,
                PolicyDocument.version == policy.version,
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
        reference = f"{document.document_key}:{document.version}:{chunk.section_ref}"
        state.update(
            {
                "eligibility_outcome": EligibilityOutcome.ELIGIBLE,
                "computed_amount_paise": amount_minor,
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
                    reason="The verified rules permit a reviewer to consider this amount.",
                    evidence_refs=(),
                    policy_refs=(reference,),
                    missing_information=(),
                ).model_dump(mode="json"),
            }
        )
        saved = save_validated_proposal(session, state, CLOCK)

    with Session(engine) as session, session.begin():
        new_run = session.get(WorkflowRun, run_id)
        assert new_run is not None
        run_service.transition_run(session, new_run, RunStatus.WAITING_FOR_APPROVAL, NOW)
    return saved.approval_id, saved.proposal_id, run_id, ticket_id, owner_id


def _reviewer_id(engine: Engine) -> UUID:
    with Session(engine) as session:
        reviewer = session.scalar(select(User).where(User.email == "reena.reviewer@example.test"))
        assert reviewer is not None
        return reviewer.id


def _workflow_state_for_saved_proposal(
    engine: Engine,
    *,
    approval_id: UUID,
    proposal_id: UUID,
    run_id: UUID,
    ticket_id: UUID,
    owner_id: UUID,
    expected_amount_paise: int,
) -> WorkflowState:
    """Build realistic graph state and tie its amount to the eligibility engine."""
    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        proposal = session.get(ActionProposal, proposal_id)
        assert ticket is not None and proposal is not None
        ticket, state = run_service.owned_ticket_context(
            session,
            ticket.customer_id,
            owner_id,
            ticket.display_id,
            run_id,
        )
        loaded = load_eligibility_input(session, ticket.display_id, ticket.customer_id)
        assert isinstance(loaded, LoadedEligibilityInput)
        decision = evaluate_eligibility(loaded.facts, loaded.policies, now=CLOCK.now_utc())
        assert isinstance(decision, EligibilityResult)
        assert decision.outcome is EligibilityOutcome.ELIGIBLE
        assert decision.amount_paise == expected_amount_paise
        assert proposal.amount_minor == decision.amount_paise
        order = session.get(Order, ticket.order_id)
        assert order is not None
        policy = select_primary_policy(
            ComplaintCategory(ticket.category), order.purchased_at, loaded.policies
        ).policy
        assert policy is not None
        document = session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.document_key == policy.document_key,
                PolicyDocument.version == policy.version,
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
        reference = f"{document.document_key}:{document.version}:{chunk.section_ref}"
        draft = DraftProposal(
            action=ProposalAction.REQUEST_REFUND_APPROVAL,
            reason="The verified rules permit a reviewer to consider this amount.",
            evidence_refs=(),
            policy_refs=(reference,),
            missing_information=(),
        )
        state.update(
            {
                "approval_id": str(approval_id),
                "eligibility_outcome": decision.outcome,
                "computed_amount_paise": decision.amount_paise,
                "policy_references": [
                    {
                        "document": document.document_key,
                        "version": document.version,
                        "section": chunk.section_ref,
                        "content": chunk.content,
                    }
                ],
                "evidence_references": [],
                "proposal_draft": draft.model_dump(mode="json"),
            }
        )
        return state


def _production_proposal_handlers(engine: Engine) -> dict[str, WorkflowHandler]:
    """Use the production validation and save nodes without invoking providers."""
    settings = Settings.model_construct(
        database_url=SecretStr("postgresql+psycopg://synthetic:synthetic@127.0.0.1/unused"),
        jwt_secret=SecretStr("synthetic-approval-workflow-secret-" + "x" * 40),
        jwt_expiry_minutes=60,
        evidence_dir=Path("."),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )
    session_factory = sessionmaker(engine, expire_on_commit=False)
    handlers = _build_handlers(
        session_factory=session_factory,
        clock=CLOCK,
        settings=settings,
        llm=cast(LLMClient, object()),
        budget=PerRunBudget(1),
        embedding=cast(EmbeddingProvider, object()),
        shipping=cast(WorkflowShippingClient, object()),
    )
    return dict(handlers)


def test_approval_validation_requires_reviewer_other_than_owner_and_pending_state(
    approval_database: MigrationControl,
) -> None:
    engine = approval_database.engine
    approval_id, _proposal_id, _run_id, _ticket_id, owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)

    with pytest.raises(approval_service.ApprovalRunNotResumableError):
        with Session(engine) as session:
            approval_service.stored_approved_decision(session, approval_id)

    with pytest.raises(ApprovalForbiddenError):
        with Session(engine) as session:
            decide_approval(session, approval_id, owner_id, ReviewerDecision.APPROVE, None, CLOCK)

    with Session(engine) as session, session.begin():
        session.execute(update(User).where(User.id == owner_id).values(role=Role.REVIEWER.value))
    try:
        with pytest.raises(ApprovalForbiddenError):
            with Session(engine) as session:
                decide_approval(
                    session, approval_id, owner_id, ReviewerDecision.APPROVE, None, CLOCK
                )
    finally:
        with Session(engine) as session, session.begin():
            session.execute(
                update(User).where(User.id == owner_id).values(role=Role.CUSTOMER.value)
            )

    with Session(engine) as session:
        result = decide_approval(
            session, approval_id, reviewer_id, ReviewerDecision.APPROVE, None, CLOCK
        )
    assert result.outcome == "approved"
    with pytest.raises(ApprovalAlreadyDecidedError):
        with Session(engine) as session:
            decide_approval(
                session, approval_id, reviewer_id, ReviewerDecision.REJECT, "No.", CLOCK
            )


def test_rejection_requires_reason_and_customer_sees_saved_reason(
    approval_database: MigrationControl,
) -> None:
    engine = approval_database.engine
    approval_id, proposal_id, run_id, ticket_id, _owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)

    with pytest.raises(ApprovalReasonRequiredError):
        with Session(engine) as session:
            decide_approval(session, approval_id, reviewer_id, ReviewerDecision.REJECT, "  ", CLOCK)
    with Session(engine) as session:
        result = decide_approval(
            session,
            approval_id,
            reviewer_id,
            ReviewerDecision.REJECT,
            "The submitted details do not support this request.",
            CLOCK,
        )
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        customer_text = ticket_service.status_text_for_ticket(session, ticket)
    assert result.outcome == "rejected"
    assert ticket is not None and ticket.status == TicketStatus.NOT_APPROVED.value
    assert customer_text == (
        "Your refund request was not approved. The submitted details do not support this request."
    )
    with Session(engine) as session:
        approval = session.get(Approval, approval_id)
        proposal = session.get(ActionProposal, proposal_id)
        run = session.get(WorkflowRun, run_id)
        refund_count = session.scalar(select(func.count()).select_from(RefundOperation))
    assert approval is not None and approval.status == ApprovalStatus.REJECTED.value
    assert approval.reason == "The submitted details do not support this request."
    assert proposal is not None and proposal.status == ApprovalStatus.REJECTED.value
    assert run is not None and run.status == RunStatus.COMPLETED.value
    assert refund_count == 0


def test_expired_approval_is_reissued_once_and_keeps_ticket_waiting(
    approval_database: MigrationControl,
) -> None:
    engine = approval_database.engine
    approval_id, proposal_id, run_id, ticket_id, _owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)
    with Session(engine) as session, session.begin():
        approval = session.get(Approval, approval_id)
        assert approval is not None
        approval.expires_at = NOW

    with Session(engine) as session:
        result = decide_approval(
            session, approval_id, reviewer_id, ReviewerDecision.REJECT, None, CLOCK
        )
    assert result.outcome == "expired_reissued"
    assert result.replacement_approval_id is not None
    with Session(engine) as session:
        old = session.get(Approval, approval_id)
        replacement = session.get(Approval, result.replacement_approval_id)
        proposal = session.get(ActionProposal, proposal_id)
        run = session.get(WorkflowRun, run_id)
        ticket = session.get(Ticket, ticket_id)
        approvals = tuple(
            session.scalars(select(Approval).where(Approval.proposal_id == proposal_id))
        )
        ticket_text = ticket_service.status_text_for_ticket(session, ticket) if ticket else None
    assert old is not None and old.status == ApprovalStatus.EXPIRED.value
    assert replacement is not None and replacement.status == ApprovalStatus.PENDING.value
    assert replacement.expires_at == NOW + timedelta(hours=24)
    assert proposal is not None and proposal.status == "pending"
    assert run is not None and run.status == RunStatus.WAITING_FOR_APPROVAL.value
    assert ticket is not None and ticket.status == TicketStatus.AWAITING_REVIEW.value
    assert ticket_text == "Your request is awaiting review."
    assert len(approvals) == 2

    with pytest.raises(ApprovalAlreadyDecidedError):
        with Session(engine) as session:
            decide_approval(
                session, approval_id, reviewer_id, ReviewerDecision.APPROVE, None, CLOCK
            )
    with Session(engine) as session:
        pending_count = session.scalar(
            select(func.count())
            .select_from(Approval)
            .where(
                Approval.proposal_id == proposal_id,
                Approval.status == ApprovalStatus.PENDING.value,
            )
        )
        ticket_after_replay = session.get(Ticket, ticket_id)
    assert pending_count == 1
    assert ticket_after_replay is not None
    assert ticket_after_replay.status == TicketStatus.AWAITING_REVIEW.value


def test_startup_expiry_reissues_one_pending_approval_and_is_replay_safe(
    approval_database: MigrationControl,
) -> None:
    engine = approval_database.engine
    approval_id, proposal_id, _run_id, ticket_id, _owner_id = _pending_approval(engine)
    with Session(engine) as session, session.begin():
        approval = session.get(Approval, approval_id)
        assert approval is not None
        approval.expires_at = NOW - timedelta(microseconds=1)

    with Session(engine) as session:
        first_count = approval_service.expire_due_approvals(session, CLOCK)
    with Session(engine) as session:
        second_count = approval_service.expire_due_approvals(session, CLOCK)
        approvals = tuple(
            session.scalars(select(Approval).where(Approval.proposal_id == proposal_id))
        )
        ticket = session.get(Ticket, ticket_id)

    assert first_count == 1
    assert second_count == 0
    assert sorted(row.status for row in approvals) == [
        ApprovalStatus.EXPIRED.value,
        ApprovalStatus.PENDING.value,
    ]
    assert ticket is not None and ticket.status == TicketStatus.AWAITING_REVIEW.value


@pytest.mark.parametrize(
    ("column", "value"),
    (("inspection_status", "failed"), ("status", "in_transit")),
)
def test_changed_return_facts_block_approval(
    approval_database: MigrationControl,
    column: str,
    value: str,
) -> None:
    engine = approval_database.engine
    approval_id, _proposal_id, _run_id, _ticket_id, _owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)
    with Session(engine) as session:
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        return_row = session.scalar(select(Return).where(Return.order_id == order.id))
        assert return_row is not None
        return_id = return_row.id
    with Session(engine) as session, session.begin():
        return_row = session.get(Return, return_id)
        assert return_row is not None
        setattr(return_row, column, value)
    try:
        with pytest.raises(ApprovalFactsChangedError):
            with Session(engine) as session:
                decide_approval(
                    session, approval_id, reviewer_id, ReviewerDecision.APPROVE, None, CLOCK
                )
    finally:
        original = "passed" if column == "inspection_status" else "received"
        with Session(engine) as session, session.begin():
            return_row = session.get(Return, return_id)
            assert return_row is not None
            setattr(return_row, column, original)


def test_concurrent_reviewers_have_one_winner(
    approval_database: MigrationControl,
) -> None:
    engine = approval_database.engine
    approval_id, _proposal_id, _run_id, _ticket_id, _owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)
    barrier = Barrier(2)

    def decide(decision: ReviewerDecision) -> str:
        barrier.wait(timeout=10)
        try:
            with Session(engine) as session:
                decide_approval(
                    session,
                    approval_id,
                    reviewer_id,
                    decision,
                    "Synthetic reason",
                    CLOCK,
                )
            return "won"
        except ApprovalAlreadyDecidedError:
            return "already_decided"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = tuple(
            future.result(timeout=30)
            for future in (
                pool.submit(decide, ReviewerDecision.APPROVE),
                pool.submit(decide, ReviewerDecision.REJECT),
            )
        )
    assert sorted(results) == ["already_decided", "won"]
    with Session(engine) as session:
        approval = session.get(Approval, approval_id)
    assert approval is not None
    assert approval.status in {ApprovalStatus.APPROVED.value, ApprovalStatus.REJECTED.value}


def test_changed_refundable_balance_blocks_approval(
    approval_database: MigrationControl,
) -> None:
    engine = approval_database.engine
    approval_id, _proposal_id, _run_id, _ticket_id, _owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)
    with Session(engine) as session:
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        order_id = order.id
        original_amount = order.paid_amount_minor
    with Session(engine) as session, session.begin():
        order = session.get(Order, order_id)
        assert order is not None
        order.paid_amount_minor = 100000
    try:
        with pytest.raises(ApprovalFactsChangedError):
            with Session(engine) as session:
                decide_approval(
                    session, approval_id, reviewer_id, ReviewerDecision.APPROVE, None, CLOCK
                )
    finally:
        with Session(engine) as session, session.begin():
            order = session.get(Order, order_id)
            assert order is not None
            order.paid_amount_minor = original_amount


def test_changed_proposal_hash_blocks_approval(
    approval_database: MigrationControl,
) -> None:
    engine = approval_database.engine
    _approval_id, proposal_id, run_id, ticket_id, _owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)
    with Session(engine) as session, session.begin():
        original = session.get(ActionProposal, proposal_id)
        assert original is not None
        altered = ActionProposal(
            run_id=run_id,
            action_type=original.action_type,
            payload=dict(original.payload),
            payload_hash="0" * 64,
            status=ApprovalStatus.PENDING.value,
            amount_minor=original.amount_minor,
            currency=original.currency,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(altered)
        session.flush()
        approval = Approval(
            proposal_id=altered.id,
            status=ApprovalStatus.PENDING.value,
            expires_at=NOW + timedelta(hours=24),
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(approval)
        session.flush()
        altered_approval_id = approval.id

    with pytest.raises(ProposalHashMismatchError):
        with Session(engine) as session:
            decide_approval(
                session,
                altered_approval_id,
                reviewer_id,
                ReviewerDecision.APPROVE,
                None,
                CLOCK,
            )
    with Session(engine) as session:
        checked_approval = session.get(Approval, altered_approval_id)
        ticket = session.get(Ticket, ticket_id)
    assert checked_approval is not None
    assert checked_approval.status == ApprovalStatus.PENDING.value
    assert ticket is not None and ticket.status == TicketStatus.AWAITING_REVIEW.value


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    (
        ("order_id", str(uuid4()), ProposalHashMismatchError),
        ("amount_minor", 1, ProposalHashMismatchError),
        ("currency", "USD", ProposalHashMismatchError),
        ("policy_version", "unselected-version", ApprovalFactsChangedError),
    ),
)
def test_material_proposal_fields_are_revalidated(
    approval_database: MigrationControl,
    field: str,
    value: object,
    error_type: type[Exception],
) -> None:
    engine = approval_database.engine
    _approval_id, proposal_id, run_id, ticket_id, _owner_id = _pending_approval(engine)
    reviewer_id = _reviewer_id(engine)
    with Session(engine) as session, session.begin():
        original = session.get(ActionProposal, proposal_id)
        assert original is not None
        payload = dict(original.payload)
        payload[field] = value
        altered = ActionProposal(
            run_id=run_id,
            action_type=original.action_type,
            payload=payload,
            payload_hash=proposal_payload_hash(payload),
            status=ApprovalStatus.PENDING.value,
            amount_minor=original.amount_minor,
            currency=original.currency,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(altered)
        session.flush()
        approval = Approval(
            proposal_id=altered.id,
            status=ApprovalStatus.PENDING.value,
            expires_at=NOW + timedelta(hours=24),
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(approval)
        session.flush()
        altered_approval_id = approval.id

    with pytest.raises(error_type):
        with Session(engine) as session:
            decide_approval(
                session,
                altered_approval_id,
                reviewer_id,
                ReviewerDecision.APPROVE,
                None,
                CLOCK,
            )
    with Session(engine) as session:
        unchanged = session.get(Approval, altered_approval_id)
        ticket = session.get(Ticket, ticket_id)
    assert unchanged is not None and unchanged.status == ApprovalStatus.PENDING.value
    assert ticket is not None and ticket.status == TicketStatus.AWAITING_REVIEW.value


class _UnusedWorkflowHandler:
    def __call__(self, state: WorkflowState) -> dict[str, object]:
        del state
        return {}


class _CountingExecutor:
    def __init__(self, inner: PostgresWorkflowExecutor) -> None:
        self.inner = inner
        self.calls: list[str] = []

    def invoke(
        self,
        state: WorkflowState | Command[object],
        *,
        run_id: str,
    ) -> WorkflowState | WorkflowStepLimitExceeded:
        self.calls.append(run_id)
        return self.inner.invoke(state, run_id=run_id)


def test_approved_run_resumes_same_thread_and_executes_p3_4(
    approval_database: MigrationControl,
) -> None:
    from app.services import refund_service
    from tests.integration.test_refund_service import PaymentStub

    engine = approval_database.engine
    approval_id, proposal_id, run_id, ticket_id, owner_id = _pending_approval(engine)
    handlers: dict[str, WorkflowHandler] = {
        name: _UnusedWorkflowHandler()
        for name in (
            "load_context",
            "classify",
            "gather_facts",
            "retrieve_policy",
            "run_rules",
            "ask_customer",
            "wait_for_customer",
            "answer_only",
            "escalate",
            "draft_proposal",
            "validate_proposal",
            "save_proposal",
            "execute_refund",
            "finish",
        )
    }
    production_proposal_handlers = _production_proposal_handlers(engine)
    handlers["validate_proposal"] = production_proposal_handlers["validate_proposal"]
    handlers["save_proposal"] = production_proposal_handlers["save_proposal"]
    handlers["run_rules"] = lambda _state: {
        "eligibility_outcome": EligibilityOutcome.ELIGIBLE,
    }
    initial = _workflow_state_for_saved_proposal(
        engine,
        approval_id=approval_id,
        proposal_id=proposal_id,
        run_id=run_id,
        ticket_id=ticket_id,
        owner_id=owner_id,
        expected_amount_paise=249900,
    )
    synthetic_draft = initial["proposal_draft"]
    assert isinstance(synthetic_draft, dict)
    handlers["draft_proposal"] = lambda _state: {"proposal_draft": synthetic_draft}
    handlers["wait_for_approval"] = wait_for_approval
    payment = PaymentStub("normal")

    def execute_refund(state: WorkflowState) -> dict[str, object]:
        with Session(engine) as session:
            result = refund_service.execute_approved_refund(
                session, UUID(state["approval_resume_id"]), payment, CLOCK
            )
        return {
            "run_status": result.run_status.value,
            "execution_status": result.operation.status,
        }

    handlers["execute_refund"] = execute_refund
    executor = _CountingExecutor(
        PostgresWorkflowExecutor(approval_database.database_url, handlers, 25)
    )
    runner = WorkflowRunner(
        engine=engine,
        session_factory=sessionmaker(engine, expire_on_commit=False),
        executor=executor,
        clock=CLOCK,
        max_request_time_seconds=10,
    )
    try:
        with Session(engine) as session, session.begin():
            run = session.get(WorkflowRun, run_id)
            assert run is not None
            run_service.transition_run(session, run, RunStatus.RUNNING, NOW)
        first = executor.invoke(initial, run_id=str(run_id))
        assert isinstance(first, dict)
        assert first.get("__interrupt__")
        runner._save_result(run_id, first, None)
        with Session(engine) as session:
            waiting_run = session.get(WorkflowRun, run_id)
            waiting_ticket = session.get(Ticket, ticket_id)
        assert waiting_run is not None
        assert waiting_run.status == RunStatus.WAITING_FOR_APPROVAL.value
        assert "phase3_stub" not in (waiting_run.metrics or {})
        assert waiting_ticket is not None
        assert waiting_ticket.status == TicketStatus.AWAITING_REVIEW.value

        reviewer_id = _reviewer_id(engine)
        with Session(engine) as session:
            decision = decide_approval(
                session, approval_id, reviewer_id, ReviewerDecision.APPROVE, None, CLOCK
            )
        assert decision.outcome == "approved"

        with Session(engine) as session:
            result = runner.resume_after_approval(session, approval_id=approval_id)
        assert result.run.run_id == run_id
        assert result.run.status is RunStatus.COMPLETED
        assert "phase3_stub" not in result.run.metrics
        assert result.run.metrics["approval_resume_id"] == str(approval_id)
        assert result.run.ticket_status is TicketStatus.RESOLVED
        with Session(engine) as session:
            ticket = session.get(Ticket, ticket_id)
            run = session.get(WorkflowRun, run_id)
            refund_count = session.scalar(select(func.count()).select_from(RefundOperation))
            saved = session.get(Approval, approval_id)
            assert ticket is not None and run is not None and saved is not None
            customer_text = ticket_service.status_text_for_ticket(session, ticket)
            owner = session.get(User, owner_id)
        assert run.thread_id == str(run_id)
        assert run.status == RunStatus.COMPLETED.value
        assert ticket.status == TicketStatus.RESOLVED.value
        assert saved.status == ApprovalStatus.APPROVED.value
        assert customer_text == "Your refund of ₹2,499 was confirmed by the payment service."
        assert owner is not None
        assert refund_count == 1

        # I reuse the completed run instead of submitting its provider operation again.
        calls_before = len(executor.calls)
        with Session(engine) as session:
            replay = runner.resume_after_approval(session, approval_id=approval_id)
        assert replay.run.run_id == run_id
        assert replay.run.status is RunStatus.COMPLETED
        assert len(executor.calls) == calls_before
        assert executor.calls == [str(run_id), str(run_id)]
    finally:
        runner.close()


def test_reissued_approval_resumes_checkpoint_with_replacement_id(
    approval_database: MigrationControl,
) -> None:
    """Resume the original interrupt using the newly approved replacement id."""
    from app.workflows.checkpointer import open_postgres_checkpointer

    engine = approval_database.engine
    old_approval_id, proposal_id, run_id, ticket_id, owner_id = _pending_approval(
        engine, order_display_id="ORD117", amount_minor=559900
    )
    interrupted_node_approval_ids: list[str] = []
    resumed_approval_ids: list[str] = []
    handlers: dict[str, WorkflowHandler] = {
        name: _UnusedWorkflowHandler()
        for name in (
            "load_context",
            "classify",
            "gather_facts",
            "retrieve_policy",
            "run_rules",
            "ask_customer",
            "wait_for_customer",
            "answer_only",
            "escalate",
            "draft_proposal",
            "validate_proposal",
            "save_proposal",
            "execute_refund",
            "finish",
        )
    }
    production_proposal_handlers = _production_proposal_handlers(engine)
    handlers["validate_proposal"] = production_proposal_handlers["validate_proposal"]
    handlers["save_proposal"] = production_proposal_handlers["save_proposal"]
    handlers["run_rules"] = lambda _state: {
        "eligibility_outcome": EligibilityOutcome.ELIGIBLE,
    }
    initial = _workflow_state_for_saved_proposal(
        engine,
        approval_id=old_approval_id,
        proposal_id=proposal_id,
        run_id=run_id,
        ticket_id=ticket_id,
        owner_id=owner_id,
        expected_amount_paise=559900,
    )
    synthetic_draft = initial["proposal_draft"]
    assert isinstance(synthetic_draft, dict)
    handlers["draft_proposal"] = lambda _state: {"proposal_draft": synthetic_draft}
    def wait_for_approval_with_id(state: WorkflowState) -> dict[str, object]:
        interrupted_node_approval_ids.append(str(state["approval_id"]))
        return wait_for_approval(state)

    handlers["wait_for_approval"] = wait_for_approval_with_id

    def execute_refund(state: WorkflowState) -> dict[str, object]:
        resumed_approval_ids.append(str(state["approval_resume_id"]))
        return {"run_status": "not_implemented_until_p3_4"}

    handlers["execute_refund"] = execute_refund
    executor = PostgresWorkflowExecutor(approval_database.database_url, handlers, 25)
    runner = WorkflowRunner(
        engine=engine,
        session_factory=sessionmaker(engine, expire_on_commit=False),
        executor=executor,
        clock=CLOCK,
        max_request_time_seconds=10,
    )
    try:
        with Session(engine) as session, session.begin():
            run = session.get(WorkflowRun, run_id)
            assert run is not None
            run_service.transition_run(session, run, RunStatus.RUNNING, NOW)
        first = executor.invoke(initial, run_id=str(run_id))
        assert isinstance(first, dict) and first.get("__interrupt__")
        runner._save_result(run_id, first, None)

        with open_postgres_checkpointer(approval_database.database_url) as saver:
            checkpoint = saver.get_tuple({"configurable": {"thread_id": str(run_id)}})
            assert checkpoint is not None
            saved_approval_id = checkpoint.checkpoint["channel_values"]["approval_id"]
        assert saved_approval_id == str(old_approval_id)

        reviewer_id = _reviewer_id(engine)
        with Session(engine) as session, session.begin():
            old_approval = session.get(Approval, old_approval_id)
            assert old_approval is not None
            old_approval.expires_at = NOW
        with Session(engine) as session:
            reissue = decide_approval(
                session,
                old_approval_id,
                reviewer_id,
                ReviewerDecision.APPROVE,
                None,
                CLOCK,
            )
        assert reissue.outcome == "expired_reissued"
        replacement_approval_id = reissue.replacement_approval_id
        assert replacement_approval_id is not None
        assert replacement_approval_id != old_approval_id

        for unverified_id in (old_approval_id, uuid4()):
            with pytest.raises(approval_service.ApprovalRunNotResumableError):
                with Session(engine) as session:
                    runner.resume_after_approval(session, approval_id=unverified_id)
        assert resumed_approval_ids == []
        with Session(engine) as session:
            waiting_run = run_service.run_by_id(session, run_id)
        assert waiting_run is not None
        assert waiting_run.status == RunStatus.WAITING_FOR_APPROVAL.value

        with Session(engine) as session:
            replacement_decision = decide_approval(
                session,
                replacement_approval_id,
                reviewer_id,
                ReviewerDecision.APPROVE,
                None,
                CLOCK,
            )
        assert replacement_decision.outcome == "approved"

        with Session(engine) as session:
            result = runner.resume_after_approval(
                session, approval_id=replacement_approval_id
            )
        assert result.run.status is RunStatus.WAITING_FOR_APPROVAL, (
            f"failure_reason={result.run.metrics.get('failure_reason')}; "
            f"status={result.run.status.value}"
        )
        assert interrupted_node_approval_ids == [
            str(old_approval_id),
            str(replacement_approval_id),
        ]
        assert resumed_approval_ids == [str(replacement_approval_id)]

        with Session(engine) as session:
            replay = runner.resume_after_approval(
                session, approval_id=replacement_approval_id
            )
        assert replay.run.status is RunStatus.WAITING_FOR_APPROVAL
        assert resumed_approval_ids == [str(replacement_approval_id)]
    finally:
        runner.close()
