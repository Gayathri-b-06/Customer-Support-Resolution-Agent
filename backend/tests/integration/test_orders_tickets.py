"""Guarded PostgreSQL tests for customer order and ticket endpoints."""

from __future__ import annotations

import logging
from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response as HttpxResponse
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_clock, get_db_session
from app.config import Settings
from app.db.models.models import Message, Order, Ticket, WorkflowRun
from app.db.repositories import ticket_repository
from app.domain.clock import FixedClock
from app.domain.enums import TicketStatus
from app.services import ticket_service
from scripts.seed_data import seed_data
from tests.app_support import build_test_app

pytestmark = pytest.mark.integration

FIXED_NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
FIXED_CLOCK = FixedClock(FIXED_NOW)
TEST_SECRET = "P1-10-synthetic-test-secret-" + "q" * 48
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@localhost:5432/orders_test"
CUSTOMER_A_EMAIL = "ananya.customer@example.test"
CUSTOMER_A_PASSWORD = "FakeCustomerOne!2026"
CUSTOMER_B_EMAIL = "bharat.customer@example.test"
CUSTOMER_B_PASSWORD = "FakeCustomerTwo!2026"


@pytest.fixture
def seeded_orders_engine(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_NOW)
    return migrated_engine


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(UNUSED_DATABASE_URL),
        test_database_url=SecretStr(UNUSED_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-evidence"),
        payment_service_url="http://localhost:8100/payments",
        shipping_service_url="http://localhost:8100/shipping",
        ticketing_service_url="http://localhost:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _client(engine: Engine) -> TestClient:
    app = build_test_app()

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = _test_settings
    app.dependency_overrides[get_clock] = lambda: FIXED_CLOCK
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def orders_client(seeded_orders_engine: Engine) -> Generator[TestClient, None, None]:
    with _client(seeded_orders_engine) as client:
        yield client


def _login(client: TestClient, email: str, password: str) -> HttpxResponse:
    return cast(
        HttpxResponse,
        client.post("/auth/login", json={"email": email, "password": password}),
    )


def _row_count(engine: Engine, model: type[Ticket] | type[Message]) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


def test_orders_and_tickets_lists_only_signed_in_customers_rows_and_totals(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    orders = orders_client.get("/orders?limit=100")
    tickets = orders_client.get("/tickets?limit=100")
    assert orders.status_code == tickets.status_code == 200
    assert orders.json()["total"] == len(orders.json()["items"]) == 15
    assert tickets.json()["total"] == len(tickets.json()["items"]) == 15
    assert all(item["display_id"] != "ORD117" for item in orders.json()["items"])
    assert all(item["display_id"] != "TKT-117" for item in tickets.json()["items"])

    assert _login(orders_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    assert orders_client.get("/orders").json()["total"] == 1
    assert orders_client.get("/tickets").json()["total"] == 1


def test_order_and_ticket_detail_are_owned_and_missing_uses_generic_404(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    assert orders_client.get("/orders/ORD102").status_code == 200
    assert orders_client.get("/tickets/TKT-102").status_code == 200
    owned_missing = orders_client.get("/orders/ORD999")
    assert owned_missing.status_code == 404
    assert owned_missing.json() == {
        "error": {"code": "not_found", "message": "We couldn't find that."}
    }
    assert orders_client.get("/tickets/TKT-999").status_code == 404
    assert orders_client.get("/orders/ORD117").content == owned_missing.content
    assert orders_client.get("/tickets/TKT-117").content == orders_client.get(
        "/tickets/TKT-999"
    ).content


def test_ticket_detail_returns_latest_owned_run_and_null_when_absent(
    orders_client: TestClient, seeded_orders_engine: Engine
) -> None:
    with Session(seeded_orders_engine) as session, session.begin():
        owned_ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        foreign_ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-117"))
        assert owned_ticket is not None
        assert foreign_ticket is not None

        started_at = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
        earlier = WorkflowRun(
            id=UUID(int=100),
            ticket_id=owned_ticket.id,
            thread_id=f"p5-4a-earlier-{uuid4()}",
            status="accepted",
            started_at=started_at,
            metrics={},
        )
        later = WorkflowRun(
            id=UUID(int=200),
            ticket_id=owned_ticket.id,
            thread_id=f"p5-4a-later-{uuid4()}",
            status="running",
            started_at=started_at,
            metrics={},
        )
        foreign_run = WorkflowRun(
            ticket_id=foreign_ticket.id,
            thread_id=f"p5-4a-foreign-{uuid4()}",
            status="accepted",
            started_at=datetime(2026, 10, 25, 19, 20, tzinfo=UTC),
            metrics={},
        )
        session.add_all([earlier, later, foreign_run])
        session.flush()
        latest_run_id = later.id

    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    owned_response = orders_client.get("/tickets/TKT-102")
    assert owned_response.status_code == 200
    assert owned_response.json()["run_id"] == str(latest_run_id)
    assert orders_client.get("/tickets/TKT-103").json()["run_id"] is None

    foreign_response = orders_client.get("/tickets/TKT-117")
    missing_response = orders_client.get("/tickets/TKT-999")
    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.content == missing_response.content


def test_ticket_status_filter_rejects_unknown_values(orders_client: TestClient) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = orders_client.get("/tickets?status=not-a-status")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_ticket_status_filter_rejects_invalid_repeated_value_without_echoing_it(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = orders_client.get(
        "/tickets?status=received&status=private-invalid-status"
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert "private-invalid-status" not in response.text


def test_ticket_status_filter_rejects_more_than_twelve_values(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    query = "&".join("status=received" for _ in range(13))
    response = orders_client.get(f"/tickets?{query}")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_ticket_status_filter_combines_statuses_and_deduplicates_values(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = orders_client.get(
        "/tickets?status=received&status=resolved&status=received&limit=100"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 15
    assert len(payload["items"]) == 15
    assert {item["status"] for item in payload["items"]} == {
        TicketStatus.RECEIVED.value,
        TicketStatus.RESOLVED.value,
    }


def test_repeated_ticket_status_filter_never_includes_another_customer(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    response = orders_client.get("/tickets?status=received&status=resolved&limit=100")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert [item["display_id"] for item in payload["items"]] == ["TKT-117"]


def test_ticket_status_filter_preserves_paging_and_single_status_results(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    all_tickets = orders_client.get("/tickets?limit=100").json()
    received = orders_client.get("/tickets?status=received&limit=100").json()
    old_single_result = [
        item["display_id"]
        for item in all_tickets["items"]
        if item["status"] == TicketStatus.RECEIVED.value
    ]
    assert [item["display_id"] for item in received["items"]] == old_single_result
    assert received["total"] == len(old_single_result) == 12

    paged = orders_client.get("/tickets?status=received&status=resolved&limit=2&offset=2")
    assert paged.status_code == 200
    page = paged.json()
    assert page["total"] == 15
    assert len(page["items"]) == 2
    assert page["offset"] == 2


def test_ticket_list_without_status_still_returns_all_customer_tickets(
    orders_client: TestClient,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = orders_client.get("/tickets?limit=100")
    assert response.status_code == 200
    assert response.json()["total"] == len(response.json()["items"]) == 15


def test_ticket_lists_can_filter_by_status(orders_client: TestClient) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = orders_client.get("/tickets?status=received&limit=100")
    assert response.status_code == 200
    assert response.json()["total"] == 12
    assert all(item["status"] == TicketStatus.RECEIVED.value for item in response.json()["items"])


def test_ticket_create_uses_fixed_time_and_preserves_original_trimmed_message(
    orders_client: TestClient, seeded_orders_engine: Engine
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    body = {"category": "refund_request", "order_id": "ORD115", "message": "  hello\n  there   "}
    response = orders_client.post("/tickets", json=body)
    assert response.status_code == 201
    result = response.json()
    assert result["display_id"] == "TKT-118"
    assert result["status"] == TicketStatus.RECEIVED.value
    assert result["status_text"] == "Received"
    assert result["summary"] == "hello there"
    assert datetime.fromisoformat(result["created_at"]) == FIXED_NOW
    assert datetime.fromisoformat(result["updated_at"]) == FIXED_NOW
    with Session(seeded_orders_engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-118"))
        assert ticket is not None
        message = session.scalar(select(Message).where(Message.ticket_id == ticket.id))
        assert message is not None and message.body == "hello\n  there"


def test_category_and_order_are_not_cross_validated(orders_client: TestClient) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    refund_without_return = orders_client.post(
        "/tickets",
        json={
            "category": "refund_request",
            "order_id": "ORD115",
            "message": "Check refund",
        },
    )
    damaged_undelivered = orders_client.post(
        "/tickets",
        json={
            "category": "damaged_item",
            "order_id": "ORD113",
            "message": "Item damaged",
        },
    )
    assert refund_without_return.status_code == damaged_undelivered.status_code == 201


def test_ticket_message_text_is_not_logged(
    orders_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    caplog.set_level(logging.INFO)
    marker = "synthetic-private-message-marker"
    response = orders_client.post(
        "/tickets",
        json={"category": "order_status", "order_id": "ORD102", "message": marker},
    )
    assert response.status_code == 201
    assert marker not in caplog.text


def test_foreign_order_and_forbidden_or_invalid_bodies_create_nothing(
    orders_client: TestClient, seeded_orders_engine: Engine
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    initial_tickets = _row_count(seeded_orders_engine, Ticket)
    initial_messages = _row_count(seeded_orders_engine, Message)
    bodies = [
        {"category": "refund_request", "order_id": "ORD117", "message": "foreign"},
        {
            "category": "refund_request",
            "order_id": "ORD102",
            "message": "text",
            "customer_id": "override",
        },
        {"category": "refund_request", "order_id": "ORD102", "message": "nul\x00text"},
    ]
    for body in bodies:
        response = orders_client.post("/tickets", json=body)
        assert response.status_code in {404, 422}
    assert orders_client.post(
        "/tickets", data={"category": "refund_request", "order_id": "ORD102", "message": "form"}
    ).status_code == 422
    assert orders_client.post(
        "/tickets",
        content='{"category":"refund_request","order_id":"ORD102","message":"wrong type"}',
        headers={"content-type": "text/plain"},
    ).status_code == 422
    assert _row_count(seeded_orders_engine, Ticket) == initial_tickets
    assert _row_count(seeded_orders_engine, Message) == initial_messages


def test_nul_message_is_rejected_before_ticket_service_or_database(
    orders_client: TestClient,
    seeded_orders_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    called = False

    def unexpected_service_call(*_args: object, **_kwargs: object) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(ticket_service, "create_ticket", unexpected_service_call)
    initial_tickets = _row_count(seeded_orders_engine, Ticket)
    response = orders_client.post(
        "/tickets",
        json={"category": "refund_request", "order_id": "ORD102", "message": "bad\x00text"},
    )
    assert response.status_code == 422
    assert called is False
    assert _row_count(seeded_orders_engine, Ticket) == initial_tickets


def test_ticket_and_first_message_roll_back_together_when_message_save_fails(
    orders_client: TestClient, seeded_orders_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    initial_tickets = _row_count(seeded_orders_engine, Ticket)
    initial_messages = _row_count(seeded_orders_engine, Message)

    def fail_after_ticket_insert(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic first-message save failure")

    monkeypatch.setattr(ticket_service, "_save_first_message", fail_after_ticket_insert)
    response = orders_client.post(
        "/tickets",
        json={
            "category": "refund_request",
            "order_id": "ORD102",
            "message": "synthetic",
        },
    )
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred."}
    }

    assert _row_count(seeded_orders_engine, Ticket) == initial_tickets
    assert _row_count(seeded_orders_engine, Message) == initial_messages


def test_retry_is_only_for_ticket_display_id_constraint_and_uses_numeric_max(
    orders_client: TestClient, seeded_orders_engine: Engine
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    with Session(seeded_orders_engine) as session:
        owner = session.scalar(select(Order.customer_id).where(Order.display_id == "ORD102"))
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert owner is not None and order is not None
        session.add(
            Ticket(
                display_id="TKT-1000",
                customer_id=owner,
                order_id=order.id,
                category="order_status",
                status="received",
                summary="numeric maximum fixture",
                created_at=FIXED_NOW,
                updated_at=FIXED_NOW,
            )
        )
        session.commit()
    response = orders_client.post(
        "/tickets", json={"category": "order_status", "order_id": "ORD102", "message": "status"}
    )
    assert response.status_code == 201
    assert response.json()["display_id"] == "TKT-1001"


def test_ticket_display_id_collision_retries_in_a_fresh_transaction(
    orders_client: TestClient,
    seeded_orders_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    with Session(seeded_orders_engine) as session:
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        session.add(
            Ticket(
                display_id="TKT-118",
                customer_id=order.customer_id,
                order_id=order.id,
                category="order_status",
                status="received",
                summary="collision fixture",
                created_at=FIXED_NOW,
                updated_at=FIXED_NOW,
            )
        )
        session.commit()

    original_highest = ticket_repository.highest_numeric_display_id
    calls = 0

    def collide_once(session: Session) -> int:
        nonlocal calls
        calls += 1
        return 117 if calls == 1 else original_highest(session)

    monkeypatch.setattr(
        ticket_repository, "highest_numeric_display_id", collide_once
    )
    response = orders_client.post(
        "/tickets",
        json={"category": "order_status", "order_id": "ORD102", "message": "status"},
    )
    assert response.status_code == 201
    assert response.json()["display_id"] == "TKT-119"
    assert calls == 2


def test_retry_exhaustion_returns_generic_error_and_other_integrity_error_is_not_retried(
    orders_client: TestClient,
    seeded_orders_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(orders_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    with Session(seeded_orders_engine) as session:
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert order is not None
        session.add(
            Ticket(
                display_id="TKT-118",
                customer_id=order.customer_id,
                order_id=order.id,
                category="order_status",
                status="received",
                summary="collision fixture",
                created_at=FIXED_NOW,
                updated_at=FIXED_NOW,
            )
        )
        session.commit()

    original_highest = ticket_repository.highest_numeric_display_id
    monkeypatch.setattr(
        ticket_repository,
        "highest_numeric_display_id",
        lambda _session: 117,
    )
    response = orders_client.post(
        "/tickets",
        json={"category": "order_status", "order_id": "ORD102", "message": "status"},
    )
    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "TICKET_CREATION_UNAVAILABLE",
            "message": "Ticket creation is temporarily unavailable.",
        }
    }
    monkeypatch.setattr(ticket_repository, "highest_numeric_display_id", original_highest)

    class FakeDiagnostic:
        constraint_name = "some_other_constraint"

    class FakeDatabaseError(Exception):
        diag = FakeDiagnostic()

    def fail_with_different_integrity_error(
        *_args: object, **_kwargs: object
    ) -> None:
        raise IntegrityError("insert message", {}, FakeDatabaseError())

    monkeypatch.setattr(
        ticket_service, "_save_first_message", fail_with_different_integrity_error
    )
    initial_count = _row_count(seeded_orders_engine, Ticket)
    not_retried = orders_client.post(
        "/tickets",
        json={"category": "order_status", "order_id": "ORD102", "message": "status"},
    )
    assert not_retried.status_code == 500
    assert _row_count(seeded_orders_engine, Ticket) == initial_count


def test_unauthenticated_and_reviewer_cannot_use_customer_endpoints(
    orders_client: TestClient,
) -> None:
    assert orders_client.get("/orders").status_code == 401
    assert orders_client.get("/tickets").status_code == 401
    reviewer_login = _login(orders_client, "reena.reviewer@example.test", "FakeReviewer!2026")
    assert reviewer_login.status_code == 200
    assert orders_client.get("/orders").status_code == 403
    assert orders_client.get("/tickets").status_code == 403
    assert orders_client.post(
        "/tickets", json={"category": "order_status", "order_id": "ORD102", "message": "x"}
    ).status_code == 403
