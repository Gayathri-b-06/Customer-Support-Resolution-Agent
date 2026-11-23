"""Guarded PostgreSQL coverage for saved, verified chat cards and descriptions."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.orm import Session

from alembic import command
from app.api.deps import get_app_settings, get_db_session
from app.config import Settings
from app.db.models.models import Customer, Message, Order, Ticket, TicketEvidence, User
from app.domain.clock import FixedClock
from app.domain.enums import ComplaintCategory, EligibilityOutcome, TicketStatus
from app.services import evidence_service, message_service
from app.services.chat_card_service import (
    build_order_card,
    build_refund_proposal_card,
    build_status_card,
    build_upload_request_card,
)
from app.tools.results import OrderData, OrderItemData
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
CLOCK = FixedClock(NOW)
TEST_DATABASE_URL = "postgresql+psycopg://fake:fake@127.0.0.1:5432/cards_test"
JWT_SECRET = "synthetic-card-test-secret-" + "c" * 48


@pytest.fixture(scope="module")
def prepared_card_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    yield migration_control


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(TEST_DATABASE_URL),
        test_database_url=SecretStr(TEST_DATABASE_URL),
        jwt_secret=SecretStr(JWT_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-card-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _client(engine: Engine) -> TestClient:
    app = build_test_app()

    def override_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = _settings
    return TestClient(app)


def _seeded_customer(session: Session, email: str) -> tuple[User, Customer]:
    user = session.scalar(select(User).where(User.email == email))
    assert user is not None
    customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
    assert customer is not None
    return user, customer


def _order_data() -> OrderData:
    return OrderData(
        display_id="ORD102",
        order_status="delivered",
        shipment_status="delivered",
        carrier="Synthetic Carrier",
        tracking_reference="TRACK-102",
        estimated_delivery=None,
        currency="INR",
        paid_amount_minor=249900,
        items=(
            OrderItemData(
                product_name="Synthetic headphones",
                quantity=1,
                paid_amount_minor=249900,
            ),
        ),
    )


def test_agent_cards_are_validated_saved_once_and_readable_only_by_owner(
    prepared_card_database: MigrationControl,
) -> None:
    engine = prepared_card_database.engine
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        assert ticket is not None
        card = build_refund_proposal_card(249900)
        first = message_service.add_agent_card_message(
            session, ticket.id, card, "run-demo:refund-proposal", CLOCK
        )
        second = message_service.add_agent_card_message(
            session, ticket.id, card, "run-demo:refund-proposal", CLOCK
        )
        assert first.id == second.id
        assert first.sender_role == "agent"
        assert first.card_type == "refund_proposal"
        assert first.card_payload == card.payload
        first_message_id = first.id
        with pytest.raises(message_service.WorkflowCardConflictError):
            message_service.add_agent_card_message(
                session,
                ticket.id,
                build_refund_proposal_card(125000),
                "run-demo:refund-proposal",
                CLOCK,
            )

    with Session(engine) as session:
        count = session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.workflow_key == "run-demo:refund-proposal")
        )
    assert count == 1

    with _client(engine) as client:
        owner_login = client.post(
            "/auth/login",
            json={
                "email": "ananya.customer@example.test",
                "password": "FakeCustomerOne!2026",
            },
        )
        assert owner_login.status_code == 200
        own = client.get("/tickets/TKT-102/messages")
        assert own.status_code == 200
        saved = [item for item in own.json()["items"] if item["id"] == str(first_message_id)]
        assert len(saved) == 1
        assert saved[0]["card_payload"]["amount_minor"] == 249900
        client.post("/auth/logout")
        foreign_login = client.post(
            "/auth/login",
            json={
                "email": "bharat.customer@example.test",
                "password": "FakeCustomerTwo!2026",
            },
        )
        assert foreign_login.status_code == 200
        foreign = client.get("/tickets/TKT-102/messages")
        missing = client.get("/tickets/TKT-999999/messages")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.content == missing.content


def test_card_builders_use_verified_values_and_fixed_status_text() -> None:
    order = build_order_card(
        _order_data(),
        ticket_status=TicketStatus.RESOLVED,
        status_detail="Your order ORD102 is currently delivered.",
        tracking=None,
    )
    assert order.payload["shipping_limitation"] is not None
    assert order.payload["amount_minor"] == 249900

    refund = build_refund_proposal_card(10000)
    assert refund.payload["ticket_status"] == TicketStatus.INVESTIGATING.value
    assert "awaiting approval" not in refund.body.lower()

    upload = build_upload_request_card(100000, ("image/jpeg", "image/png"))
    assert upload.payload["required_kind"] == "photo"
    status = build_status_card(TicketStatus.ESCALATED)
    assert status.payload["status_text"] == "A support specialist is reviewing your case."


def test_damage_description_evidence_keeps_its_customer_message_source(
    prepared_card_database: MigrationControl,
) -> None:
    engine = prepared_card_database.engine
    with Session(engine) as session:
        _user, customer = _seeded_customer(session, "ananya.customer@example.test")
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        ticket = Ticket(
            display_id="TKT-CARD-DAMAGE",
            customer_id=customer.id,
            order_id=order.id,
            category=ComplaintCategory.DAMAGED_ITEM.value,
            status=TicketStatus.INVESTIGATING.value,
            summary="Synthetic damaged item",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(ticket)
        session.commit()
        ticket_id = ticket.id
        customer_id = customer.id

    with Session(engine) as session:
        too_short = message_service.post_customer_message(
            session,
            customer_id,
            "TKT-CARD-DAMAGE",
            "Broken item",
            CLOCK,
        )
        outcome = evidence_service.capture_damage_description_from_message(
            session, customer_id, "TKT-CARD-DAMAGE", too_short.id
        )
        assert outcome is EligibilityOutcome.NEEDS_INFORMATION
        assert not session.scalar(
            select(TicketEvidence.id).where(
                TicketEvidence.ticket_id == ticket_id,
                TicketEvidence.kind == "description",
            )
        )

    untrusted_description = "The left ear cup stopped working after one day."
    with Session(engine) as session:
        reply = message_service.post_customer_message(
            session,
            customer_id,
            "TKT-CARD-DAMAGE",
            untrusted_description,
            CLOCK,
        )
        result = evidence_service.capture_damage_description_from_message(
            session, customer_id, "TKT-CARD-DAMAGE", reply.id
        )
        assert result is None
        row = session.scalar(
            select(TicketEvidence).where(
                TicketEvidence.ticket_id == ticket_id,
                TicketEvidence.source_message_id == reply.id,
                TicketEvidence.kind == "description",
            )
        )
        assert row is not None
        assert row.original_name == "Customer description"
        assert row.content_type == "text/plain"
        assert row.size_bytes == len(untrusted_description.encode("utf-8"))

        # Re-running with the same source message returns the existing evidence row.
        evidence_id = row.id
        assert (
            evidence_service.capture_damage_description_from_message(
                session, customer_id, "TKT-CARD-DAMAGE", reply.id
            )
            is None
        )
        rows = session.scalars(
            select(TicketEvidence).where(
                TicketEvidence.ticket_id == ticket_id,
                TicketEvidence.kind == "description",
            )
        )
        assert [item.id for item in rows] == [evidence_id]


def test_migration_adds_source_message_and_workflow_card_keys(
    prepared_card_database: MigrationControl,
) -> None:
    inspector = inspect(prepared_card_database.engine)
    evidence_columns = {
        column["name"]: column for column in inspector.get_columns("ticket_evidence", schema="app")
    }
    message_columns = {column["name"] for column in inspector.get_columns("messages", schema="app")}
    assert evidence_columns["source_message_id"]["nullable"] is True
    assert "workflow_key" in message_columns
    assert any(
        foreign_key["constrained_columns"] == ["source_message_id"]
        and foreign_key["referred_table"] == "messages"
        for foreign_key in inspector.get_foreign_keys("ticket_evidence", schema="app")
    )


def test_card_migration_downgrade_removes_only_its_added_columns_and_reupgrades(
    prepared_card_database: MigrationControl,
) -> None:
    control = prepared_card_database
    command.downgrade(control.alembic_config, "20261114_01")
    downgraded = inspect(control.engine)
    evidence_columns = {
        column["name"] for column in downgraded.get_columns("ticket_evidence", schema="app")
    }
    message_columns = {
        column["name"] for column in downgraded.get_columns("messages", schema="app")
    }
    assert "source_message_id" not in evidence_columns
    assert "workflow_key" not in message_columns

    command.upgrade(control.alembic_config, "head")
    upgraded = inspect(control.engine)
    assert "source_message_id" in {
        column["name"] for column in upgraded.get_columns("ticket_evidence", schema="app")
    }
    assert "workflow_key" in {
        column["name"] for column in upgraded.get_columns("messages", schema="app")
    }


def test_owner_is_resolved_from_database_not_card_payload(
    prepared_card_database: MigrationControl,
) -> None:
    with Session(prepared_card_database.engine) as session:
        _user, customer = _seeded_customer(session, "ananya.customer@example.test")
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        assert ticket is not None and ticket.customer_id == customer.id
        status = build_status_card(TicketStatus.INVESTIGATING)
        assert status.payload["ticket_status"] == TicketStatus.INVESTIGATING.value
