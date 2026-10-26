"""Guarded PostgreSQL checks for database-backed eligibility facts."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from app.db.models.models import (
    Customer,
    Order,
    RefundOperation,
    Return,
    Ticket,
    TicketEvidence,
    User,
)
from app.domain.enums import EligibilityOutcome, ReasonCode
from app.services.eligibility import EligibilityResult, NotApplicableError, evaluate_eligibility
from app.services.eligibility_loader import (
    LoadedEligibilityInput,
    MultipleReturnsError,
    _summarize_operations,
    load_eligibility_input,
)
from scripts.ingest_policies import ingest_policies
from scripts.seed_data import seed_data

pytestmark = pytest.mark.integration

FIXED_REFERENCE = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
FIXED_NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
EXPECTED = {
    "TKT-102": (EligibilityOutcome.ELIGIBLE, None),
    "TKT-103": (EligibilityOutcome.INELIGIBLE, ReasonCode.RETURN_WINDOW_EXPIRED),
    "TKT-104": (EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.INSPECTION_PENDING),
    "TKT-105": (EligibilityOutcome.INELIGIBLE, ReasonCode.INSPECTION_FAILED),
    "TKT-106": (EligibilityOutcome.ESCALATE, ReasonCode.CONDITION_UNKNOWN),
    "TKT-107": (EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.RETURN_IN_TRANSIT),
    "TKT-108": (EligibilityOutcome.ESCALATE, ReasonCode.RETURN_STATUS_UNKNOWN),
    "TKT-109": (EligibilityOutcome.ESCALATE, ReasonCode.DELIVERY_DATE_MISSING),
    "TKT-116": (EligibilityOutcome.NOT_YET_ELIGIBLE, ReasonCode.RETURN_NOT_RECEIVED),
    "TKT-112": (EligibilityOutcome.ESCALATE, ReasonCode.DAMAGE_WINDOW_EXPIRED),
}


@pytest.fixture
def seeded_eligibility_engine(migrated_engine: Engine) -> Engine:
    """Seed synthetic rows before ingesting the policy versions they use."""
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_REFERENCE)
        ingest_policies(connection)
    return migrated_engine


def _customer_id(session: Session, email: str) -> UUID:
    statement = (
        select(Customer.id)
        .join(User, Customer.user_id == User.id)
        .where(User.email == email)
    )
    customer_id = session.scalar(statement)
    assert customer_id is not None
    return customer_id


def _evaluate(session: Session, ticket_id: str, customer_id: UUID) -> EligibilityResult:
    loaded = load_eligibility_input(session, ticket_id, customer_id)
    if isinstance(loaded, EligibilityResult):
        return loaded
    return evaluate_eligibility(loaded.facts, loaded.policies, now=FIXED_NOW)


def _add_refund_operation(
    session: Session, order: Order, return_row: Return, status: str, amount: int = 100
) -> RefundOperation:
    run_id = session.execute(
        text(
            """INSERT INTO app.workflow_runs (ticket_id, thread_id, status)
               SELECT tickets.id, :thread_id, 'completed'
               FROM app.tickets WHERE tickets.order_id = :order_id
               ORDER BY tickets.display_id LIMIT 1 RETURNING id"""
        ),
        {"thread_id": f"synthetic-{order.display_id}-{status}-{amount}", "order_id": order.id},
    ).scalar_one()
    proposal_id = session.execute(
        text(
            """INSERT INTO app.action_proposals
               (run_id, action_type, payload, payload_hash, status, amount_minor, currency)
               VALUES (:run_id, 'refund', '{}'::jsonb, :payload_hash, 'pending', :amount, 'INR')
               RETURNING id"""
        ),
        {
            "run_id": run_id,
            "payload_hash": str(run_id).replace("-", "").ljust(64, "0"),
            "amount": amount,
        },
    ).scalar_one()
    operation_id = session.execute(
        text(
            """INSERT INTO app.refund_operations
               (order_id, return_id, proposal_id, amount_minor, currency, idempotency_key, status)
               VALUES (:order_id, :return_id, :proposal_id, :amount, 'INR', :key, :status)
               RETURNING id"""
        ),
        {
            "order_id": order.id,
            "return_id": return_row.id,
            "proposal_id": proposal_id,
            "amount": amount,
            "key": f"synthetic-{run_id}",
            "status": status,
        },
    ).scalar_one()
    return session.get(RefundOperation, operation_id)  # type: ignore[return-value]


@pytest.mark.parametrize(("ticket_id", "expected"), EXPECTED.items())
def test_seeded_ticket_eligibility_matches_expected(
    seeded_eligibility_engine: Engine,
    ticket_id: str,
    expected: tuple[EligibilityOutcome, ReasonCode | None],
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        result = _evaluate(session, ticket_id, customer_id)
    assert (result.outcome, result.reason) == expected


def test_second_customer_owns_ord117_but_first_customer_gets_generic_denial(
    seeded_eligibility_engine: Engine,
) -> None:
    with Session(seeded_eligibility_engine) as session:
        second = _customer_id(session, "bharat.customer@example.test")
        first = _customer_id(session, "ananya.customer@example.test")
        assert _evaluate(session, "TKT-117", second).outcome is EligibilityOutcome.ELIGIBLE
        denied = _evaluate(session, "TKT-117", first)
    assert (denied.outcome, denied.reason) == (
        EligibilityOutcome.ESCALATE,
        ReasonCode.ORDER_NOT_VERIFIED,
    )


@pytest.mark.parametrize("ticket_id", ["TKT-113", "TKT-114", "TKT-115"])
def test_order_status_seeded_tickets_are_not_applicable_for_their_owner(
    seeded_eligibility_engine: Engine, ticket_id: str
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        with pytest.raises(
            NotApplicableError,
            match="order_status tickets do not use refund eligibility",
        ):
            load_eligibility_input(session, ticket_id, customer_id)


def test_other_customer_gets_generic_denial_before_order_status_not_applicable(
    seeded_eligibility_engine: Engine,
) -> None:
    with Session(seeded_eligibility_engine) as session:
        other_customer_id = _customer_id(session, "bharat.customer@example.test")
        result = load_eligibility_input(session, "TKT-113", other_customer_id)
    assert isinstance(result, EligibilityResult)
    assert (result.outcome, result.reason) == (
        EligibilityOutcome.ESCALATE,
        ReasonCode.ORDER_NOT_VERIFIED,
    )


@pytest.mark.parametrize("category", ["refund_request", "damaged_item"])
def test_ticket_without_return_row_is_not_yet_eligible(
    seeded_eligibility_engine: Engine, category: str
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        order = session.scalar(select(Order).where(Order.display_id == "ORD115"))
        assert order is not None
        order.delivered_at = FIXED_REFERENCE - timedelta(hours=1)
        session.flush()
        ticket_id = f"TKT-NO-RETURN-{category}"
        ticket = Ticket(
            display_id=ticket_id,
            customer_id=customer_id,
            order_id=order.id,
            category=category,
            status="received",
            created_at=FIXED_REFERENCE,
        )
        session.add(ticket)
        session.flush()
        if category == "damaged_item":
            session.add_all(
                [
                    TicketEvidence(
                        ticket_id=ticket.id,
                        kind="description",
                        storage_key=f"synthetic/{ticket_id}/description",
                        original_name="note.txt",
                        content_type="text/plain",
                        size_bytes=1,
                        sha256="c" * 64,
                    ),
                    TicketEvidence(
                        ticket_id=ticket.id,
                        kind="photo",
                        storage_key=f"synthetic/{ticket_id}/photo",
                        original_name="item.png",
                        content_type="image/png",
                        size_bytes=1,
                        sha256="d" * 64,
                    ),
                ]
            )
            session.flush()
        result = _evaluate(session, ticket_id, customer_id)
    assert (result.outcome, result.reason) == (
        EligibilityOutcome.NOT_YET_ELIGIBLE,
        ReasonCode.RETURN_NOT_RECEIVED,
    )


@pytest.mark.parametrize("owner_field", ["ticket", "order"])
def test_each_owner_record_is_compared_to_signed_in_customer(
    seeded_eligibility_engine: Engine, owner_field: str
) -> None:
    with Session(seeded_eligibility_engine) as session:
        first = _customer_id(session, "ananya.customer@example.test")
        second = _customer_id(session, "bharat.customer@example.test")
        if owner_field == "ticket":
            session.execute(
                text("UPDATE app.tickets SET customer_id = :other WHERE display_id = 'TKT-102'"),
                {"other": second},
            )
        else:
            session.execute(
                text("UPDATE app.orders SET customer_id = :other WHERE display_id = 'ORD102'"),
                {"other": second},
            )
        session.flush()
        denied = _evaluate(session, "TKT-102", first)
    assert (denied.outcome, denied.reason) == (
        EligibilityOutcome.ESCALATE,
        ReasonCode.ORDER_NOT_VERIFIED,
    )


@pytest.mark.parametrize("ticket_id", ["TKT-110", "TKT-111"])
def test_damage_ticket_needs_both_evidence_kinds_then_becomes_eligible(
    seeded_eligibility_engine: Engine, ticket_id: str
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        missing = _evaluate(session, ticket_id, customer_id)
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_id))
        assert ticket is not None
        session.execute(
            text(
                """INSERT INTO app.ticket_evidence
                   (ticket_id, kind, storage_key, original_name, content_type, size_bytes, sha256)
                   VALUES (:ticket_id, 'description', :description_key, 'note.txt', 'text/plain', 1,
                           :description_hash),
                           (:ticket_id, 'photo', :photo_key, 'item.png', 'image/png', 1,
                            :photo_hash)"""
            ),
            {
                "ticket_id": ticket.id,
                "description_key": f"synthetic/{ticket_id}/description",
                "photo_key": f"synthetic/{ticket_id}/photo",
                "description_hash": "a" * 64,
                "photo_hash": "b" * 64,
            },
        )
        session.flush()
        complete = _evaluate(session, ticket_id, customer_id)
    assert (missing.outcome, missing.reason) == (
        EligibilityOutcome.NEEDS_INFORMATION,
        ReasonCode.EVIDENCE_MISSING,
    )
    assert (complete.outcome, complete.reason) == (EligibilityOutcome.ELIGIBLE, None)


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_failed_or_cancelled_refund_allows_eligibility_again(
    seeded_eligibility_engine: Engine, status: str
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        return_row = session.scalar(select(Return).where(Return.order_id == order.id))
        assert return_row is not None
        _add_refund_operation(session, order, return_row, status)
        session.flush()
        result = _evaluate(session, "TKT-102", customer_id)
    assert (result.outcome, result.reason) == (EligibilityOutcome.ELIGIBLE, None)


def test_succeeded_refund_for_return_is_active_duplicate_even_at_zero_balance(
    seeded_eligibility_engine: Engine,
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        return_row = session.scalar(select(Return).where(Return.order_id == order.id))
        assert return_row is not None
        _add_refund_operation(session, order, return_row, "succeeded", order.paid_amount_minor)
        session.flush()
        result = _evaluate(session, "TKT-102", customer_id)
    assert (result.outcome, result.reason) == (
        EligibilityOutcome.INELIGIBLE,
        ReasonCode.DUPLICATE_ACTIVE_REFUND,
    )


def test_reserved_refund_for_another_return_reduces_order_balance(
    seeded_eligibility_engine: Engine,
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        current_return = session.scalar(select(Return).where(Return.order_id == order.id))
        assert current_return is not None
        loaded = load_eligibility_input(session, "TKT-102", customer_id)
        assert isinstance(loaded, LoadedEligibilityInput)
        other_return = Return(
            order_id=order.id,
            status="received",
            inspection_status="passed",
            requested_at=FIXED_REFERENCE,
            received_at=FIXED_REFERENCE,
        )
        session.add(other_return)
        session.flush()
        _add_refund_operation(session, order, other_return, "reserved", 1)
        session.flush()
        operations = tuple(
            session.scalars(select(RefundOperation).where(RefundOperation.order_id == order.id))
        )
        _, reserved, duplicate = _summarize_operations(operations, current_return.id)
        facts = replace(
            loaded.facts,
            reserved_other_operations_paise=reserved,
            active_refund_for_return=duplicate,
        )
        result = evaluate_eligibility(facts, loaded.policies, now=FIXED_NOW)
    assert reserved == 1
    assert (result.outcome, result.reason) == (
        EligibilityOutcome.ESCALATE,
        ReasonCode.AMOUNT_EXCEEDS_BALANCE,
    )


def test_multiple_returns_raise_typed_ambiguity_without_inventing_a_decision(
    seeded_eligibility_engine: Engine,
) -> None:
    with Session(seeded_eligibility_engine) as session:
        customer_id = _customer_id(session, "ananya.customer@example.test")
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        session.add(Return(order_id=order.id, status="received", inspection_status="passed"))
        session.flush()
        with pytest.raises(MultipleReturnsError):
            load_eligibility_input(session, "TKT-102", customer_id)


def test_seeded_orders_have_at_most_one_return_row(seeded_eligibility_engine: Engine) -> None:
    with seeded_eligibility_engine.connect() as connection:
        duplicate_returns = connection.execute(
            text(
                """SELECT orders.display_id FROM app.orders
                   JOIN app.returns ON returns.order_id = orders.id
                   GROUP BY orders.id, orders.display_id HAVING count(returns.id) > 1"""
            )
        ).scalars().all()
    assert duplicate_returns == []
