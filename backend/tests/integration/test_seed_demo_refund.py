"""Guarded PostgreSQL checks for the synthetic demo refund order seeder."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient
from httpx import Response as HttpxResponse
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db_session
from app.config import Settings
from app.db.models.models import Customer, Order, OrderItem, Return, Ticket, User
from app.domain.enums import EligibilityOutcome
from app.services.eligibility import EligibilityResult, evaluate_eligibility
from app.services.eligibility_loader import load_eligibility_input
from scripts.ingest_policies import ingest_policies
from scripts.seed_data import KOLKATA, SEED_PEOPLE, seed_data
from scripts.seed_demo_refund import (
    DemoRefundSeedError,
    seed_demo_refund_rows,
    validate_dev_database_url,
)
from tests.app_support import build_test_app

pytestmark = pytest.mark.integration

FIXED_NOW = datetime(2026, 12, 9, 16, 30, tzinfo=UTC)
DEMO_ORDER_ID = "ORD-DEMO-1"
TEST_SECRET = "seed-demo-synthetic-secret-" + "q" * 48
SHIPPING_FIXTURES_PATH = (
    Path(__file__).resolve().parents[3]
    / "mock_services"
    / "app"
    / "shipping"
    / "fixtures.json"
)


@pytest.fixture
def seeded_demo_engine(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_NOW)
        ingest_policies(connection)
    return migrated_engine


def _counts(engine: Engine) -> tuple[int, int, int]:
    with Session(engine) as session:
        return tuple(
            session.scalar(select(func.count()).select_from(model)) or 0
            for model in (Order, OrderItem, Return)
        )  # type: ignore[return-value]


@pytest.mark.parametrize(
    "demo_order_id", ["ORD-DEMO-1", "ORD-DEMO-2", "ORD-DEMO-3"]
)
def test_demo_seeder_id_has_matching_shipping_fixture(demo_order_id: str) -> None:
    fixture_data = json.loads(SHIPPING_FIXTURES_PATH.read_text(encoding="utf-8"))
    assert isinstance(fixture_data, dict)
    fixture_rows = fixture_data.get("orders")
    assert isinstance(fixture_rows, list)
    demo_rows = [
        row
        for row in fixture_rows
        if isinstance(row, dict) and row.get("order_reference") == demo_order_id
    ]
    assert len(demo_rows) == 1
    demo_row = demo_rows[0]
    assert demo_row.get("status") == "delivered"
    delivered_at = demo_row.get("delivered_at")
    assert isinstance(delivered_at, str)
    assert datetime.fromisoformat(delivered_at) == (
        FIXED_NOW.astimezone(KOLKATA) - timedelta(days=3)
    )


def test_demo_refund_dry_run_writes_nothing(seeded_demo_engine: Engine) -> None:
    before = _counts(seeded_demo_engine)

    with Session(seeded_demo_engine) as session, session.begin():
        preview = seed_demo_refund_rows(
            session, DEMO_ORDER_ID, FIXED_NOW, dry_run=True
        )
        assert preview.order.display_id == DEMO_ORDER_ID
        assert preview.order.currency == "INR"
        assert preview.order.paid_amount_minor == 249900
        assert preview.item.paid_amount_minor == 249900
        assert preview.return_row.status == "received"
        assert preview.return_row.inspection_status == "passed"

    assert _counts(seeded_demo_engine) == before


def test_demo_refund_inserts_exactly_one_order_item_and_return(
    seeded_demo_engine: Engine,
) -> None:
    before = _counts(seeded_demo_engine)

    with Session(seeded_demo_engine) as session, session.begin():
        seed_demo_refund_rows(session, DEMO_ORDER_ID, FIXED_NOW)

    assert _counts(seeded_demo_engine) == tuple(count + 1 for count in before)
    local_now = FIXED_NOW.astimezone(KOLKATA)
    with Session(seeded_demo_engine) as session:
        order = session.scalar(select(Order).where(Order.display_id == DEMO_ORDER_ID))
        assert order is not None
        item = session.scalar(select(OrderItem).where(OrderItem.order_id == order.id))
        return_row = session.scalar(select(Return).where(Return.order_id == order.id))
        assert item is not None and return_row is not None
        assert order.delivered_at == local_now - timedelta(days=3)
        assert order.purchased_at == FIXED_NOW - timedelta(days=30)
        assert order.status == "delivered" and order.shipment_status == "delivered"
        assert order.currency == "INR" and order.paid_amount_minor == 249900
        assert item.product_name == "Orion wireless headphones"
        assert item.quantity == 1 and item.paid_amount_minor == 249900
        assert return_row.status == "received"
        assert return_row.inspection_status == "passed"
        assert return_row.requested_at == local_now - timedelta(hours=2)
        assert return_row.received_at == local_now
        assert return_row.received_at - return_row.requested_at == timedelta(hours=2)


def test_demo_refund_duplicate_display_id_is_refused(seeded_demo_engine: Engine) -> None:
    with Session(seeded_demo_engine) as session, session.begin():
        seed_demo_refund_rows(session, DEMO_ORDER_ID, FIXED_NOW)

    with Session(seeded_demo_engine) as session, pytest.raises(DemoRefundSeedError):
        seed_demo_refund_rows(session, DEMO_ORDER_ID, FIXED_NOW)


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+psycopg://synthetic:synthetic@127.0.0.1:5432/csra_test",
        "postgresql+psycopg://synthetic:synthetic@db.example:5432/support_agent",
        "postgresql+psycopg://synthetic:synthetic@127.0.0.1:5432/support_agent_prod",
    ],
)
def test_demo_refund_guard_refuses_non_dev_database_urls(database_url: str) -> None:
    with pytest.raises(DemoRefundSeedError):
        validate_dev_database_url(database_url)


def test_demo_refund_is_eligible_through_real_loader_and_engine(
    seeded_demo_engine: Engine,
) -> None:
    with Session(seeded_demo_engine) as session, session.begin():
        seeded = seed_demo_refund_rows(session, DEMO_ORDER_ID, FIXED_NOW)
        user = session.scalar(select(User).where(User.email == SEED_PEOPLE[0].email))
        assert user is not None
        customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
        assert customer is not None
        ticket = Ticket(
            display_id="TKT-DEMO-ELIGIBILITY",
            customer_id=customer.id,
            order_id=seeded.order.id,
            category="refund_request",
            status="received",
            summary="Synthetic eligibility test ticket",
            created_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        session.add(ticket)
        session.flush()

        loaded = load_eligibility_input(
            session, ticket.display_id, customer.id
        )
        assert not isinstance(loaded, EligibilityResult)
        result = evaluate_eligibility(loaded.facts, loaded.policies, now=FIXED_NOW)

    assert result.outcome is EligibilityOutcome.ELIGIBLE
    assert result.amount_paise == 249900


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr("postgresql+psycopg://fake:fake@localhost:5432/demo_test"),
        test_database_url=SecretStr("postgresql+psycopg://fake:fake@localhost:5432/demo_test"),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


def test_hyphenated_demo_id_resolves_through_customer_api(
    seeded_demo_engine: Engine,
) -> None:
    with Session(seeded_demo_engine) as session, session.begin():
        seed_demo_refund_rows(session, DEMO_ORDER_ID, FIXED_NOW)

    app = build_test_app()

    def override_session() -> Iterator[Session]:
        with Session(seeded_demo_engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = _test_settings
    with TestClient(app, raise_server_exceptions=False) as client:
        login = cast(
            HttpxResponse,
            client.post(
                "/auth/login",
                json={"email": "ananya.customer@example.test", "password": "FakeCustomerOne!2026"},
            ),
        )
        assert login.status_code == 200
        response = client.get("/orders/ORD-DEMO-1")
    assert response.status_code == 200
    assert response.json()["display_id"] == DEMO_ORDER_ID
