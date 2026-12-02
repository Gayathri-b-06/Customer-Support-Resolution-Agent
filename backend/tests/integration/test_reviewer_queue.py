"""Guarded PostgreSQL checks for reviewer queue tabs, notes and access."""

from __future__ import annotations

import hashlib
from collections.abc import Generator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.agents.schemas import ProposalAction
from app.api.deps import get_app_settings, get_clock, get_db_session
from app.config import Settings
from app.db.models.models import (
    ActionProposal,
    Approval,
    Customer,
    Order,
    OrderItem,
    PolicyChunk,
    PolicyDocument,
    RefundOperation,
    Return,
    Ticket,
    TicketEvidence,
    TicketNote,
    User,
    WorkflowRun,
)
from app.db.repositories import eligibility_repository
from app.domain.clock import FixedClock, business_date_from_utc
from app.domain.enums import (
    ApprovalStatus,
    ComplaintCategory,
    EligibilityOutcome,
    InspectionStatus,
    NoteKind,
    ReasonCode,
    RefundOperationStatus,
    ReturnStatus,
    Role,
    RunStatus,
    TicketStatus,
)
from app.services import run_service
from app.services.eligibility import evaluate_eligibility
from app.services.eligibility_loader import LoadedEligibilityInput, load_eligibility_input
from app.services.policy_params import select_primary_policy
from app.services.proposal_service import save_validated_proposal
from app.workflows.runner import WorkflowRunner
from app.workflows.state import WorkflowState
from scripts.ingest_policies import ingest_policies_with_embeddings
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)
TEST_SECRET = "p3-3-reviewer-test-secret-" + "x" * 48
SYNTHETIC_DATABASE_URL = "postgresql+psycopg://fake:fake@127.0.0.1:5432/reviewer_test"
CUSTOMER_EMAIL = "ananya.customer@example.test"
CUSTOMER_PASSWORD = "FakeCustomerOne!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"


@pytest.fixture(scope="module")
def reviewer_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    ingest_policies_with_embeddings(migration_control.engine, None)
    yield migration_control
    migration_control.downgrade()


def _settings(evidence_directory: Path | None = None) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(SYNTHETIC_DATABASE_URL),
        test_database_url=SecretStr(SYNTHETIC_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=evidence_directory or Path("synthetic-review-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


class _Phase3StubExecutor:
    def invoke(self, state: WorkflowState | Command[object], *, run_id: str) -> WorkflowState:
        assert run_id
        if isinstance(state, Command):
            resume = state.resume
            assert isinstance(resume, dict)
            resume_id = resume.get("approval_resume_id")
            assert isinstance(resume_id, str)
            return {
                "run_status": "not_implemented_until_phase3",
                "approval_resume_id": resume_id,
            }
        return {"run_status": "not_implemented_until_phase3"}


def _client(
    engine: Engine,
    workflow_runner: WorkflowRunner | None = None,
    evidence_directory: Path | None = None,
) -> TestClient:
    app = build_test_app(workflow_runner=workflow_runner)

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = lambda: _settings(evidence_directory)
    app.dependency_overrides[get_clock] = lambda: CLOCK
    return TestClient(app)


def _create_photo_evidence(
    engine: Engine, ticket_display_id: str, evidence_directory: Path
) -> UUID:
    contents = b"synthetic photo bytes"
    storage_key = uuid4().hex
    evidence_directory.mkdir(parents=True, exist_ok=True)
    (evidence_directory / storage_key).write_bytes(contents)
    with Session(engine) as session, session.begin():
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        assert ticket is not None
        evidence = TicketEvidence(
            ticket_id=ticket.id,
            kind="photo",
            storage_key=storage_key,
            original_name="synthetic.png",
            content_type="image/png",
            size_bytes=len(contents),
            sha256=hashlib.sha256(contents).hexdigest(),
            created_at=NOW,
        )
        session.add(evidence)
        session.flush()
        return evidence.id


def test_reviewer_downloads_evidence_for_queue_visible_ticket(
    reviewer_database: MigrationControl, tmp_path: Path
) -> None:
    _approval_id, _proposal_id, ticket_id, *_rest = _create_pending_approval(
        reviewer_database.engine
    )
    ticket_display_id = _ticket_display_id(reviewer_database.engine, ticket_id)
    evidence_directory = tmp_path / "review-evidence"
    evidence_id = _create_photo_evidence(
        reviewer_database.engine, ticket_display_id, evidence_directory
    )
    with _client(reviewer_database.engine, evidence_directory=evidence_directory) as client:
        _login(client, Role.REVIEWER)
        response = client.get(f"/tickets/{ticket_display_id}/evidence/{evidence_id}")
    assert response.status_code == 200, response.text
    assert response.content == b"synthetic photo bytes"


def test_customer_gets_identical_not_found_for_another_customers_evidence(
    reviewer_database: MigrationControl, tmp_path: Path
) -> None:
    evidence_directory = tmp_path / "customer-evidence"
    evidence_id = _create_photo_evidence(
        reviewer_database.engine, "TKT-117", evidence_directory
    )
    with _client(reviewer_database.engine, evidence_directory=evidence_directory) as client:
        _login(client, Role.CUSTOMER)
        foreign = client.get(f"/tickets/TKT-117/evidence/{evidence_id}")
        missing = client.get(f"/tickets/TKT-102/evidence/{uuid4()}")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content


def test_reviewer_cannot_download_evidence_for_ticket_outside_queue(
    reviewer_database: MigrationControl, tmp_path: Path
) -> None:
    evidence_directory = tmp_path / "nonqueue-evidence"
    evidence_id = _create_photo_evidence(
        reviewer_database.engine, "TKT-113", evidence_directory
    )
    with _client(reviewer_database.engine, evidence_directory=evidence_directory) as client:
        _login(client, Role.REVIEWER)
        response = client.get(f"/tickets/TKT-113/evidence/{evidence_id}")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "We couldn't find that."}
    }


def _login(client: TestClient, role: Role) -> None:
    email, password = (
        (CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
        if role is Role.CUSTOMER
        else (REVIEWER_EMAIL, REVIEWER_PASSWORD)
    )
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200


def _create_pending_approval(engine: Engine) -> tuple[UUID, UUID, UUID, UUID, UUID, UUID]:
    ticket_id = uuid4()
    run_id = uuid4()
    with Session(engine) as session, session.begin():
        user = session.scalar(select(User).where(User.email == CUSTOMER_EMAIL))
        assert user is not None
        customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
        assert customer is not None
        source_order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert source_order is not None
        source_items = tuple(
            session.scalars(select(OrderItem).where(OrderItem.order_id == source_order.id))
        )
        assert source_items
        order = Order(
            display_id=f"ORD-P33-{uuid4().hex[:10]}",
            customer_id=customer.id,
            status="delivered",
            shipment_status="delivered",
            currency="INR",
            paid_amount_minor=source_order.paid_amount_minor,
            purchased_at=source_order.purchased_at,
            delivered_at=source_order.delivered_at,
            estimated_delivery=source_order.estimated_delivery,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(order)
        session.flush()
        session.add_all(
            [
                OrderItem(
                    order_id=order.id,
                    product_name=item.product_name,
                    quantity=item.quantity,
                    paid_amount_minor=item.paid_amount_minor,
                    created_at=NOW,
                )
                for item in source_items
            ]
        )
        assert order.delivered_at is not None
        return_record = Return(
            order_id=order.id,
            status=ReturnStatus.RECEIVED.value,
            requested_at=order.delivered_at + timedelta(hours=1),
            received_at=order.delivered_at + timedelta(hours=2),
            inspection_status=InspectionStatus.PASSED.value,
            created_at=order.delivered_at + timedelta(hours=1),
            updated_at=NOW,
        )
        ticket = Ticket(
            id=ticket_id,
            display_id=f"TKT-P33-{uuid4().hex[:10]}",
            customer_id=customer.id,
            order_id=order.id,
            category=ComplaintCategory.REFUND_REQUEST.value,
            status=TicketStatus.INVESTIGATING.value,
            summary="Synthetic reviewer queue test",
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
        session.add_all([return_record, ticket, run])
        session.flush()
        customer_id = customer.id
        order_id = order.id
        return_id = return_record.id

    with Session(engine) as session:
        fetched_order = session.get(Order, order_id)
        assert fetched_order is not None
        policy = select_primary_policy(
            ComplaintCategory.REFUND_REQUEST,
            fetched_order.purchased_at,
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
        policy_ref = f"{document.document_key}:{document.version}:{chunk.section_ref}"
        state: WorkflowState = {
            "run_id": str(run_id),
            "customer_id": str(customer_id),
            "ticket_id": str(ticket_id),
            "order_id": str(order_id),
            "complaint_category": ComplaintCategory.REFUND_REQUEST,
            "policy_date": business_date_from_utc(fetched_order.purchased_at).isoformat(),
            "eligibility_outcome": EligibilityOutcome.ELIGIBLE,
            "computed_amount_paise": fetched_order.paid_amount_minor,
            "policy_references": [
                {
                    "document": document.document_key,
                    "version": document.version,
                    "section": chunk.section_ref,
                    "content": chunk.content,
                }
            ],
            "evidence_references": [],
            "proposal_draft": {
                "action": ProposalAction.REQUEST_REFUND_APPROVAL.value,
                "reason": "Synthetic reviewer approval case.",
                "evidence_refs": [],
                "policy_refs": [policy_ref],
                "missing_information": [],
            },
        }
        saved = save_validated_proposal(session, state, CLOCK)

    with Session(engine) as session, session.begin():
        fetched_run = session.get(WorkflowRun, run_id)
        assert fetched_run is not None
        run_service.transition_run(session, fetched_run, RunStatus.WAITING_FOR_APPROVAL, NOW)
    return saved.approval_id, saved.proposal_id, ticket_id, run_id, customer_id, return_id


def _create_escalation(engine: Engine) -> tuple[str, UUID]:
    with Session(engine) as session, session.begin():
        user = session.scalar(select(User).where(User.email == CUSTOMER_EMAIL))
        assert user is not None
        customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
        assert customer is not None
        order = session.scalar(select(Order).where(Order.display_id == "ORD106"))
        assert order is not None
        ticket = Ticket(
            display_id=f"TKT-P33-E-{uuid4().hex[:8]}",
            customer_id=customer.id,
            order_id=order.id,
            category=ComplaintCategory.DAMAGED_ITEM.value,
            status=TicketStatus.ESCALATED.value,
            summary="Synthetic escalated ticket",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(ticket)
        session.flush()
        run_id = uuid4()
        run = WorkflowRun(
            id=run_id,
            ticket_id=ticket.id,
            thread_id=str(run_id),
            status=RunStatus.ESCALATED.value,
            metrics={"reason_code": ReasonCode.CONDITION_UNKNOWN.value},
            started_at=NOW,
            completed_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add_all([ticket, run])
        session.flush()
        return ticket.display_id, ticket.id


def _create_excluded_ticket(engine: Engine, status: TicketStatus) -> str:
    with Session(engine) as session, session.begin():
        user = session.scalar(select(User).where(User.email == CUSTOMER_EMAIL))
        assert user is not None
        customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
        assert customer is not None
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        ticket = Ticket(
            display_id=f"TKT-P33-X-{uuid4().hex[:8]}",
            customer_id=customer.id,
            order_id=order.id,
            category=ComplaintCategory.REFUND_REQUEST.value,
            status=status.value,
            summary="Synthetic excluded queue ticket",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(ticket)
        session.flush()
        return ticket.display_id


def test_order_status_ticket_never_appears_in_any_reviewer_tab(
    reviewer_database: MigrationControl,
) -> None:
    excluded_ids = {
        _create_excluded_ticket(reviewer_database.engine, TicketStatus.NOT_ELIGIBLE),
        _create_excluded_ticket(reviewer_database.engine, TicketStatus.WAITING),
    }
    with _client(reviewer_database.engine) as client:
        _login(client, Role.REVIEWER)
        for tab in ("pending", "in_progress", "completed", "rejected"):
            response = client.get("/approvals", params={"tab": tab})
            assert response.status_code == 200
            assert all(item["category"] != "order_status" for item in response.json()["items"])
            assert excluded_ids.isdisjoint(item["ticket_id"] for item in response.json()["items"])


def test_reviewer_queue_tabs_follow_approval_and_provider_state(
    reviewer_database: MigrationControl,
) -> None:
    approval_id, proposal_id, ticket_id, _run_id, owner_id, return_id = _create_pending_approval(
        reviewer_database.engine
    )
    with Session(reviewer_database.engine) as session:
        loaded = load_eligibility_input(
            session, _ticket_display_id(reviewer_database.engine, ticket_id), owner_id
        )
        assert isinstance(loaded, LoadedEligibilityInput)
        current_result = evaluate_eligibility(loaded.facts, loaded.policies, now=NOW)
        assert current_result.outcome is EligibilityOutcome.ELIGIBLE, current_result
    runner = WorkflowRunner(
        engine=reviewer_database.engine,
        session_factory=sessionmaker(reviewer_database.engine, expire_on_commit=False),
        executor=_Phase3StubExecutor(),
        clock=CLOCK,
        max_request_time_seconds=5,
    )
    with _client(reviewer_database.engine, runner) as client:
        _login(client, Role.REVIEWER)
        pending = client.get("/approvals", params={"tab": "pending"}).json()
        pending_item = next(item for item in pending["items"] if item["id"] == str(approval_id))
        with Session(reviewer_database.engine) as session:
            proposal = session.get(ActionProposal, proposal_id)
            assert proposal is not None
            assert pending_item["amount_minor"] == proposal.amount_minor
        assert pending_item["refund_status"] is None

        detail = client.get(f"/approvals/{approval_id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["customer_name"] == "Ananya Rao"
        assert detail.json()["decided_by_name"] is None
        assert detail.json()["decided_at"] is None
        assert detail.json()["amount_minor"] == pending_item["amount_minor"]
        assert detail.json()["policy_refs"]
        assert detail.json()["returns"]

        response = client.post(
            f"/approvals/{approval_id}/decision",
            json={"decision": "approve", "reason": "  Matches verified facts.  "},
        )
        assert response.status_code == 200, response.text
        assert set(response.json()) == {"approval_id", "decision", "status", "reason"}
        assert response.json() == {
            "approval_id": str(approval_id),
            "decision": "approve",
            "status": "approved",
            "reason": "Matches verified facts.",
        }
        assert "refund" not in response.text.casefold()
        decided_detail = client.get(f"/approvals/{approval_id}")
        assert decided_detail.status_code == 200, decided_detail.text
        assert decided_detail.json()["decided_by_name"] == "Reena Iyer"
        assert datetime.fromisoformat(
            decided_detail.json()["decided_at"].replace("Z", "+00:00")
        ) == NOW
        with Session(reviewer_database.engine) as session:
            saved_run = session.get(WorkflowRun, _run_id)
            saved_ticket = session.get(Ticket, ticket_id)
            assert (
                session.scalar(
                    select(RefundOperation.id).where(RefundOperation.proposal_id == proposal_id)
                )
                is None
            )
            assert saved_run is not None and saved_ticket is not None
            assert saved_run.metrics is not None
            assert saved_run.thread_id == str(_run_id)
            assert saved_run.status == RunStatus.WAITING_FOR_APPROVAL.value
            assert saved_run.metrics["phase3_stub"] is True
            assert saved_run.metrics["approval_resume_id"] == str(approval_id)
            assert saved_ticket.status == TicketStatus.AWAITING_REVIEW.value

        in_progress = client.get("/approvals", params={"tab": "in_progress"}).json()
        in_progress_item = next(
            item for item in in_progress["items"] if item["id"] == str(approval_id)
        )
        assert in_progress_item["approval_status"] == "approved"
        assert in_progress_item["refund_status"] is None

        with Session(reviewer_database.engine) as session, session.begin():
            proposal = session.get(ActionProposal, proposal_id)
            ticket = session.get(Ticket, ticket_id)
            assert proposal is not None and ticket is not None
            order = session.get(Order, ticket.order_id)
            assert order is not None
            session.add(
                RefundOperation(
                    order_id=order.id,
                    return_id=return_id,
                    proposal_id=proposal_id,
                    amount_minor=proposal.amount_minor,
                    currency=proposal.currency,
                    idempotency_key=f"synthetic-review-{uuid4().hex}",
                    status=RefundOperationStatus.SUCCEEDED.value,
                    provider_reference="synthetic-provider-ref",
                    created_at=NOW + timedelta(minutes=1),
                    updated_at=NOW + timedelta(minutes=1),
                )
            )

        completed = client.get("/approvals", params={"tab": "completed"}).json()
        completed_item = next(item for item in completed["items"] if item["id"] == str(approval_id))
        assert completed_item["refund_status"] == "succeeded"

        (
            rejected_approval_id,
            rejected_proposal_id,
            rejected_ticket_id,
            rejected_run_id,
            _rejected_owner_id,
            _rejected_return_id,
        ) = _create_pending_approval(reviewer_database.engine)
        rejected = client.post(
            f"/approvals/{rejected_approval_id}/decision",
            json={"decision": "reject", "reason": "The cited evidence does not support this."},
        )
        assert rejected.status_code == 200, rejected.text
        assert rejected.json() == {
            "approval_id": str(rejected_approval_id),
            "decision": "reject",
            "status": "rejected",
            "reason": "The cited evidence does not support this.",
        }
        rejected_tab = client.get("/approvals", params={"tab": "rejected"}).json()
        rejected_item = next(
            item for item in rejected_tab["items"] if item["id"] == str(rejected_approval_id)
        )
        with Session(reviewer_database.engine) as session:
            rejected_proposal = session.get(ActionProposal, rejected_proposal_id)
            rejected_approval = session.get(Approval, rejected_approval_id)
            rejected_ticket = session.get(Ticket, rejected_ticket_id)
            rejected_run = session.get(WorkflowRun, rejected_run_id)
            refund_count = session.scalar(
                select(func.count())
                .select_from(RefundOperation)
                .where(RefundOperation.proposal_id == rejected_proposal_id)
            )
            assert (
                rejected_proposal is not None
                and rejected_approval is not None
                and rejected_ticket is not None
                and rejected_run is not None
            )
            assert rejected_item["amount_minor"] == rejected_proposal.amount_minor
            assert rejected_approval.reason == "The cited evidence does not support this."
            assert rejected_ticket.status == TicketStatus.NOT_APPROVED.value
            assert rejected_run.status == RunStatus.COMPLETED.value
            assert refund_count == 0

        rejected_ticket_display_id = _ticket_display_id(
            reviewer_database.engine, rejected_ticket_id
        )

    with _client(reviewer_database.engine) as customer_client:
        _login(customer_client, Role.CUSTOMER)
        customer_ticket = customer_client.get(f"/tickets/{rejected_ticket_display_id}")
    assert customer_ticket.status_code == 200
    assert customer_ticket.json()["status_text"] == (
        "Your refund request was not approved. "
        "The cited evidence does not support this."
    )
    assert isinstance(customer_ticket.json()["status_text"], str)


@pytest.mark.parametrize(
    ("reason", "expected_code"),
    [
        ("", "APPROVAL_REASON_REQUIRED"),
        ("   ", "APPROVAL_REASON_REQUIRED"),
        ("x" * 4001, "INVALID_REQUEST"),
    ],
)
def test_invalid_rejection_reason_changes_nothing(
    reviewer_database: MigrationControl,
    reason: str,
    expected_code: str,
) -> None:
    (
        approval_id,
        proposal_id,
        ticket_id,
        run_id,
        _owner_id,
        _return_id,
    ) = _create_pending_approval(reviewer_database.engine)
    with _client(reviewer_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.post(
            f"/approvals/{approval_id}/decision",
            json={"decision": "reject", "reason": reason},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == expected_code

    with Session(reviewer_database.engine) as session:
        approval = session.get(Approval, approval_id)
        proposal = session.get(ActionProposal, proposal_id)
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
        refund_count = session.scalar(
            select(func.count())
            .select_from(RefundOperation)
            .where(RefundOperation.proposal_id == proposal_id)
        )
    assert approval is not None and approval.status == ApprovalStatus.PENDING.value
    assert approval.reason is None and approval.decision is None and approval.decided_at is None
    assert proposal is not None and proposal.status == ApprovalStatus.PENDING.value
    assert ticket is not None and ticket.status == TicketStatus.AWAITING_REVIEW.value
    assert run is not None and run.status == RunStatus.WAITING_FOR_APPROVAL.value
    assert refund_count == 0


def test_reject_replay_is_already_decided_without_second_status_change(
    reviewer_database: MigrationControl,
) -> None:
    approval_id, proposal_id, ticket_id, run_id, _owner_id, _return_id = (
        _create_pending_approval(reviewer_database.engine)
    )
    request_body = {"decision": "reject", "reason": "The evidence is insufficient."}
    with _client(reviewer_database.engine) as client:
        _login(client, Role.REVIEWER)
        first = client.post(f"/approvals/{approval_id}/decision", json=request_body)
        assert first.status_code == 200
        second = client.post(f"/approvals/{approval_id}/decision", json=request_body)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "APPROVAL_ALREADY_DECIDED"
    with Session(reviewer_database.engine) as session:
        approval = session.get(Approval, approval_id)
        proposal = session.get(ActionProposal, proposal_id)
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
        refunds = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.proposal_id == proposal_id)
            )
        )
    assert approval is not None
    assert approval.status == ApprovalStatus.REJECTED.value
    assert approval.reason == "The evidence is insufficient."
    assert proposal is not None and proposal.status == ApprovalStatus.REJECTED.value
    assert ticket is not None and ticket.status == TicketStatus.NOT_APPROVED.value
    assert run is not None and run.status == RunStatus.COMPLETED.value
    assert refunds == ()


def test_reject_expired_approval_returns_expired_then_replay_is_already_decided(
    reviewer_database: MigrationControl,
) -> None:
    approval_id, proposal_id, ticket_id, run_id, _owner_id, _return_id = (
        _create_pending_approval(reviewer_database.engine)
    )
    with Session(reviewer_database.engine) as session, session.begin():
        approval = session.get(Approval, approval_id)
        assert approval is not None
        approval.expires_at = NOW

    request_body = {"decision": "reject", "reason": "No longer current."}
    with _client(reviewer_database.engine) as client:
        _login(client, Role.REVIEWER)
        first = client.post(f"/approvals/{approval_id}/decision", json=request_body)
        second = client.post(f"/approvals/{approval_id}/decision", json=request_body)
    assert first.status_code == 409
    assert first.json()["error"]["code"] == "APPROVAL_EXPIRED"
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "APPROVAL_ALREADY_DECIDED"

    with Session(reviewer_database.engine) as session:
        old_approval = session.get(Approval, approval_id)
        approvals = tuple(
            session.scalars(
                select(Approval).where(Approval.proposal_id == proposal_id)
            )
        )
        proposal = session.get(ActionProposal, proposal_id)
        ticket = session.get(Ticket, ticket_id)
        run = session.get(WorkflowRun, run_id)
        refunds = tuple(
            session.scalars(
                select(RefundOperation).where(RefundOperation.proposal_id == proposal_id)
            )
        )
    assert old_approval is not None and old_approval.status == ApprovalStatus.EXPIRED.value
    assert sum(row.status == ApprovalStatus.PENDING.value for row in approvals) == 1
    assert len(approvals) == 2
    assert proposal is not None and proposal.status == ApprovalStatus.PENDING.value
    assert ticket is not None and ticket.status == TicketStatus.AWAITING_REVIEW.value
    assert run is not None and run.status == RunStatus.WAITING_FOR_APPROVAL.value
    assert refunds == ()


def test_reviewer_queue_flags_expired_reconciling_and_failed_states(
    reviewer_database: MigrationControl,
) -> None:
    approval_id, proposal_id, ticket_id, _run_id, _owner_id, return_id = _create_pending_approval(
        reviewer_database.engine
    )
    with Session(reviewer_database.engine) as session, session.begin():
        approval = session.get(Approval, approval_id)
        proposal = session.get(ActionProposal, proposal_id)
        assert approval is not None and proposal is not None
        approval.status = ApprovalStatus.EXPIRED.value
        replacement = Approval(
            proposal_id=proposal_id,
            status=ApprovalStatus.PENDING.value,
            expires_at=NOW + timedelta(hours=24),
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(replacement)
        session.flush()

    with _client(reviewer_database.engine) as client:
        _login(client, Role.REVIEWER)
        pending = client.get("/approvals", params={"tab": "pending"}).json()
        item = next(
            row
            for row in pending["items"]
            if row["ticket_id"] == _ticket_display_id(reviewer_database.engine, ticket_id)
        )
        assert "Expired" in [flag["code"] for flag in item["flags"]]

    (
        reconciling_approval_id,
        reconciling_proposal_id,
        reconciling_ticket_id,
        _,
        _,
        reconciling_return_id,
    ) = _create_pending_approval(reviewer_database.engine)
    with Session(reviewer_database.engine) as session, session.begin():
        approval = session.get(Approval, reconciling_approval_id)
        proposal = session.get(ActionProposal, reconciling_proposal_id)
        ticket = session.get(Ticket, reconciling_ticket_id)
        assert approval is not None and proposal is not None and ticket is not None
        approval.status = ApprovalStatus.APPROVED.value
        order = session.get(Order, ticket.order_id)
        assert order is not None
        session.add(
            RefundOperation(
                order_id=order.id,
                return_id=reconciling_return_id,
                proposal_id=reconciling_proposal_id,
                amount_minor=proposal.amount_minor,
                currency=proposal.currency,
                idempotency_key=f"synthetic-reconciling-{uuid4().hex}",
                status=RefundOperationStatus.PENDING_RECONCILIATION.value,
                created_at=NOW,
                updated_at=NOW,
            )
        )

    failed_approval_id, failed_proposal_id, failed_ticket_id, _, _, failed_return_id = (
        _create_pending_approval(reviewer_database.engine)
    )
    with Session(reviewer_database.engine) as session, session.begin():
        approval = session.get(Approval, failed_approval_id)
        assert approval is not None
        approval.status = ApprovalStatus.APPROVED.value
        ticket = session.get(Ticket, failed_ticket_id)
        proposal = session.get(ActionProposal, failed_proposal_id)
        assert ticket is not None and proposal is not None
        order = session.get(Order, ticket.order_id)
        assert order is not None
        session.add(
            RefundOperation(
                order_id=order.id,
                return_id=failed_return_id,
                proposal_id=failed_proposal_id,
                amount_minor=proposal.amount_minor,
                currency=proposal.currency,
                idempotency_key=f"synthetic-failed-{uuid4().hex}",
                status=RefundOperationStatus.FAILED.value,
                created_at=NOW,
                updated_at=NOW,
            )
        )
    with _client(reviewer_database.engine) as client:
        _login(client, Role.REVIEWER)
        in_progress = client.get("/approvals", params={"tab": "in_progress"}).json()
        items = [
            row
            for row in in_progress["items"]
            if row["id"] in {str(reconciling_approval_id), str(failed_approval_id)}
        ]
        flags = {flag["code"] for row in items for flag in row["flags"]}
        assert {"Reconciling", "Failed"}.issubset(flags)


def test_escalation_detail_and_handled_note_are_reviewer_only(
    reviewer_database: MigrationControl,
) -> None:
    ticket_display_id, ticket_id = _create_escalation(reviewer_database.engine)
    secret_note = "Reviewer-only synthetic note"
    with Session(reviewer_database.engine) as session:
        run = session.scalar(select(WorkflowRun).where(WorkflowRun.ticket_id == ticket_id))
        assert run is not None
        run_id = run.id
        proposal_count_before = session.scalar(
            select(func.count())
            .select_from(ActionProposal)
            .where(ActionProposal.run_id == run_id)
        )
        refund_count_before = session.scalar(
            select(func.count())
            .select_from(RefundOperation)
            .join(ActionProposal, RefundOperation.proposal_id == ActionProposal.id)
            .where(ActionProposal.run_id == run_id)
        )
    assert proposal_count_before == refund_count_before == 0
    with _client(reviewer_database.engine) as reviewer_client:
        _login(reviewer_client, Role.REVIEWER)
        pending = reviewer_client.get("/approvals", params={"tab": "pending"}).json()
        escalation = next(item for item in pending["items"] if item["id"] == ticket_display_id)
        assert escalation["item_type"] == "escalation"
        assert escalation["flags"] == [{"code": "Escalated", "reason_code": "CONDITION_UNKNOWN"}]
        detail = reviewer_client.get(f"/tickets/{ticket_display_id}/review")
        assert detail.status_code == 200
        assert detail.json()["customer_name"] == "Ananya Rao"
        assert detail.json()["reason_code"] == "CONDITION_UNKNOWN"
        note = reviewer_client.post(
            f"/tickets/{ticket_display_id}/notes",
            json={"kind": "note", "body": secret_note},
        )
        assert note.status_code == 201
        handled = reviewer_client.post(
            f"/tickets/{ticket_display_id}/notes",
            json={"kind": "handled_manually", "body": "Handled in review."},
        )
        assert handled.status_code == 201
        duplicate_handled = reviewer_client.post(
            f"/tickets/{ticket_display_id}/notes",
            json={"kind": "handled_manually", "body": "Ignored on replay."},
        )
        assert duplicate_handled.status_code == 201
        assert duplicate_handled.json()["id"] == handled.json()["id"]
        escalation_decision = reviewer_client.post(
            f"/approvals/{ticket_id}/decision",
            json={"decision": "reject", "reason": "Escalations are not approvals."},
        )
        assert escalation_decision.status_code == 404
        detail_after = reviewer_client.get(f"/tickets/{ticket_display_id}/review").json()
        assert any(row["body"] == secret_note for row in detail_after["notes"])
        remaining_pending = reviewer_client.get("/approvals", params={"tab": "pending"}).json()
        assert all(row["id"] != ticket_display_id for row in remaining_pending["items"])
        completed = reviewer_client.get("/approvals", params={"tab": "completed"}).json()
        assert any(row["id"] == ticket_display_id for row in completed["items"])

    with Session(reviewer_database.engine) as session:
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        assert ticket.status == TicketStatus.ESCALATED.value
        notes = tuple(session.scalars(select(TicketNote).where(TicketNote.ticket_id == ticket_id)))
        assert sum(note.kind == NoteKind.HANDLED_MANUALLY.value for note in notes) == 1

    with _client(reviewer_database.engine) as customer_client:
        _login(customer_client, Role.CUSTOMER)
        ticket_response = customer_client.get(f"/tickets/{ticket_display_id}")
        messages_response = customer_client.get(f"/tickets/{ticket_display_id}/messages")
        timeline_response = customer_client.get(f"/runs/{run_id}/events")
        assert ticket_response.status_code == 200
        assert messages_response.status_code == 200
        assert timeline_response.status_code == 200
        for response in (ticket_response, messages_response, timeline_response):
            assert "decided_by_name" not in response.text
            assert "decided_at" not in response.text
        assert secret_note not in ticket_response.text
        assert secret_note not in messages_response.text
        assert secret_note not in timeline_response.text
        assert "Handled in review." not in messages_response.text
        assert "Handled in review." not in timeline_response.text

    with Session(reviewer_database.engine) as session:
        proposal_count_after = session.scalar(
            select(func.count())
            .select_from(ActionProposal)
            .where(ActionProposal.run_id == run_id)
        )
        refund_count_after = session.scalar(
            select(func.count())
            .select_from(RefundOperation)
            .join(ActionProposal, RefundOperation.proposal_id == ActionProposal.id)
            .where(ActionProposal.run_id == run_id)
        )
    assert proposal_count_after == proposal_count_before == 0
    assert refund_count_after == refund_count_before == 0


def test_reviewer_role_guards_and_identical_404_for_missing_or_unavailable_records(
    reviewer_database: MigrationControl,
) -> None:
    ticket_display_id, _ticket_id = _create_escalation(reviewer_database.engine)
    with _client(reviewer_database.engine) as client:
        customer_response = client.get("/approvals")
        assert customer_response.status_code == 401
        _login(client, Role.CUSTOMER)
        assert client.get("/approvals").status_code == 403
        assert client.get(f"/approvals/{uuid4()}").status_code == 403
        assert client.get(f"/tickets/{ticket_display_id}/review").status_code == 403
        assert (
            client.post(f"/approvals/{uuid4()}/decision", json={"decision": "approve"}).status_code
            == 403
        )
        assert (
            client.post(
                f"/tickets/{ticket_display_id}/notes", json={"body": "No access"}
            ).status_code
            == 403
        )

    with _client(reviewer_database.engine) as client:
        _login(client, Role.REVIEWER)
        unknown_approval = client.get(f"/approvals/{uuid4()}")
        order_status_approval = _create_order_status_approval_id(reviewer_database.engine)
        unavailable_approval = client.get(f"/approvals/{order_status_approval}")
        assert unknown_approval.status_code == unavailable_approval.status_code == 404
        assert unknown_approval.content == unavailable_approval.content
        unknown_escalation = client.get("/tickets/TKT-DOES-NOT-EXIST/review")
        non_escalated = client.get("/tickets/TKT-113/review")
        assert unknown_escalation.status_code == non_escalated.status_code == 404
        assert unknown_escalation.content == non_escalated.content


def _create_order_status_approval_id(engine: Engine) -> UUID:
    with Session(engine) as session, session.begin():
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-113"))
        assert ticket is not None
        run = WorkflowRun(
            ticket_id=ticket.id,
            thread_id=str(uuid4()),
            status=RunStatus.WAITING_FOR_APPROVAL.value,
            metrics={},
            started_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(run)
        session.flush()
        proposal = ActionProposal(
            run_id=run.id,
            action_type="request_refund_approval",
            payload={"order_id": str(ticket.order_id)},
            payload_hash="0" * 64,
            status=ApprovalStatus.PENDING.value,
            amount_minor=100,
            currency="INR",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(proposal)
        session.flush()
        approval = Approval(
            proposal_id=proposal.id,
            status=ApprovalStatus.PENDING.value,
            expires_at=NOW + timedelta(hours=24),
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(approval)
        session.flush()
        return approval.id


def _ticket_display_id(engine: Engine, ticket_id: UUID) -> str:
    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        assert ticket is not None
        return ticket.display_id
