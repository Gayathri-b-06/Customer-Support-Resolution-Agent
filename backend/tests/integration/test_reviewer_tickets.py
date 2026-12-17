"""Guarded integration coverage for the reviewer-only all-tickets endpoint."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, event, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db_session
from app.config import Settings
from app.db.models.models import Customer, Order, Ticket, User
from app.domain.enums import ComplaintCategory, Role, TicketStatus
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
SAME_UPDATED_AT = datetime(2030, 1, 1, tzinfo=UTC)
TEST_SECRET = "p5-12-reviewer-tickets-secret-" + "x" * 40
SYNTHETIC_DATABASE_URL = "postgresql+psycopg://fake:fake@127.0.0.1:5432/tickets_test"
CUSTOMER_EMAIL = "ananya.customer@example.test"
CUSTOMER_PASSWORD = "FakeCustomerOne!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"
RESPONSE_KEYS = {"items", "total", "limit", "offset"}
ROW_KEYS = {
    "display_id",
    "category",
    "order_display_id",
    "customer_name",
    "status",
    "updated_at",
}


@pytest.fixture(scope="module")
def reviewer_tickets_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)

    with Session(migration_control.engine) as session, session.begin():
        customer = session.scalar(
            select(Customer)
            .join(User, User.id == Customer.user_id)
            .where(User.email == CUSTOMER_EMAIL)
        )
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert customer is not None
        assert order is not None
        session.add_all(
            [
                Ticket(
                    display_id=f"TKT-P512-{number:03}",
                    customer_id=customer.id,
                    order_id=order.id,
                    category=ComplaintCategory.DAMAGED_ITEM.value,
                    status=TicketStatus.RECEIVED.value,
                    updated_at=SAME_UPDATED_AT,
                )
                for number in range(1, 6)
            ]
        )

    yield migration_control
    migration_control.downgrade()


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(SYNTHETIC_DATABASE_URL),
        test_database_url=SecretStr(SYNTHETIC_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-reviewer-tickets-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _client(engine: Engine) -> TestClient:
    app = build_test_app()

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = _settings
    return TestClient(app)


def _login(client: TestClient, role: Role) -> None:
    email, password = (
        (CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
        if role is Role.CUSTOMER
        else (REVIEWER_EMAIL, REVIEWER_PASSWORD)
    )
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text


def test_reviewer_all_tickets_route_is_registered() -> None:
    assert "/reviewer/tickets" in build_test_app().openapi()["paths"]


def test_anonymous_cannot_list_reviewer_tickets(
    reviewer_tickets_database: MigrationControl,
) -> None:
    with _client(reviewer_tickets_database.engine) as client:
        response = client.get("/reviewer/tickets")
    assert response.status_code == 401


def test_customer_cannot_list_reviewer_tickets(
    reviewer_tickets_database: MigrationControl,
) -> None:
    with _client(reviewer_tickets_database.engine) as client:
        _login(client, Role.CUSTOMER)
        response = client.get("/reviewer/tickets")
    assert response.status_code == 403


def test_reviewer_list_has_exact_public_fields_and_includes_order_status(
    reviewer_tickets_database: MigrationControl,
) -> None:
    with _client(reviewer_tickets_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get("/reviewer/tickets?category=order_status&limit=100")

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert body["limit"] == 100
    assert body["offset"] == 0
    assert body["total"] == len(body["items"]) == 3
    assert all(set(row) == ROW_KEYS for row in body["items"])
    assert all(row["category"] == ComplaintCategory.ORDER_STATUS.value for row in body["items"])
    assert "@" not in response.text


@pytest.mark.parametrize(
    ("query", "expected_category", "expected_status"),
    [
        ("category=order_status", ComplaintCategory.ORDER_STATUS.value, None),
        ("status=resolved", None, TicketStatus.RESOLVED.value),
    ],
)
def test_reviewer_filters_use_single_existing_enum_values(
    reviewer_tickets_database: MigrationControl,
    query: str,
    expected_category: str | None,
    expected_status: str | None,
) -> None:
    with _client(reviewer_tickets_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get(f"/reviewer/tickets?{query}&limit=100")

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert items
    if expected_category is not None:
        assert all(item["category"] == expected_category for item in items)
    if expected_status is not None:
        assert all(item["status"] == expected_status for item in items)


@pytest.mark.parametrize("query", ["status=not-a-status", "category=not-a-category"])
def test_unknown_reviewer_ticket_filter_returns_422(
    reviewer_tickets_database: MigrationControl, query: str
) -> None:
    with _client(reviewer_tickets_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get(f"/reviewer/tickets?{query}")
    assert response.status_code == 422


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1"])
def test_reviewer_ticket_paging_rejects_out_of_range_values(
    reviewer_tickets_database: MigrationControl, query: str
) -> None:
    with _client(reviewer_tickets_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get(f"/reviewer/tickets?{query}")
    assert response.status_code == 422


def test_reviewer_ticket_total_uses_a_separate_count_with_the_same_filters(
    reviewer_tickets_database: MigrationControl,
) -> None:
    engine = reviewer_tickets_database.engine
    with Session(engine) as session:
        expected_filtered_count = session.scalar(
            select(func.count())
            .select_from(Ticket)
            .where(Ticket.category == ComplaintCategory.DAMAGED_ITEM.value)
            .where(Ticket.status == TicketStatus.RECEIVED.value)
        )
    captured_statements: list[str] = []

    def capture_statement(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        captured_statements.append(statement.lower())

    event.listen(engine, "before_cursor_execute", capture_statement)
    try:
        with _client(engine) as client:
            _login(client, Role.REVIEWER)
            response = client.get(
                "/reviewer/tickets?category=damaged_item&status=received&limit=1&offset=0"
            )
    finally:
        event.remove(engine, "before_cursor_execute", capture_statement)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == expected_filtered_count
    assert body["total"] > len(body["items"]) == 1
    count_statements = [statement for statement in captured_statements if "count(" in statement]
    page_statements = [
        statement
        for statement in captured_statements
        if "select" in statement and "from app.tickets" in statement and "count(" not in statement
    ]
    assert len(count_statements) == 1
    assert len(page_statements) == 1
    assert "category" in count_statements[0]
    assert "status" in count_statements[0]
    assert "category" in page_statements[0]
    assert "status" in page_statements[0]


def test_reviewer_ticket_pages_with_identical_updated_at_do_not_overlap_or_skip(
    reviewer_tickets_database: MigrationControl,
) -> None:
    with _client(reviewer_tickets_database.engine) as client:
        _login(client, Role.REVIEWER)
        all_items_response = client.get(
            "/reviewer/tickets?category=damaged_item&limit=100&offset=0"
        )
        assert all_items_response.status_code == 200, all_items_response.text
        all_items = all_items_response.json()["items"]
        pages: list[dict[str, object]] = []
        for offset in range(0, len(all_items), 2):
            page_response = client.get(
                f"/reviewer/tickets?category=damaged_item&limit=2&offset={offset}"
            )
            assert page_response.status_code == 200, page_response.text
            pages.extend(page_response.json()["items"])

    assert pages == all_items
    display_ids = [item["display_id"] for item in pages]
    assert len(display_ids) == len(set(display_ids))
    expected_test_ids = [f"TKT-P512-{number:03}" for number in range(1, 6)]
    assert display_ids[:5] == expected_test_ids
    assert all(
        datetime.fromisoformat(str(item["updated_at"])) == SAME_UPDATED_AT
        for item in pages[:5]
    )


def test_reviewer_ticket_order_is_newest_first_with_fixed_timestamps(
    reviewer_tickets_database: MigrationControl,
) -> None:
    fixed_tickets = [
        ("TKT-P512-SORT-001", datetime(2030, 1, 1, tzinfo=UTC)),
        ("TKT-P512-SORT-002", datetime(2031, 1, 1, tzinfo=UTC)),
        ("TKT-P512-SORT-003", datetime(2032, 1, 1, tzinfo=UTC)),
    ]
    with Session(reviewer_tickets_database.engine) as session, session.begin():
        customer = session.scalar(
            select(Customer)
            .join(User, User.id == Customer.user_id)
            .where(User.email == CUSTOMER_EMAIL)
        )
        order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
        assert customer is not None
        assert order is not None
        session.add_all(
            [
                Ticket(
                    display_id=display_id,
                    customer_id=customer.id,
                    order_id=order.id,
                    category=ComplaintCategory.ORDER_STATUS.value,
                    status=TicketStatus.RECEIVED.value,
                    updated_at=updated_at,
                )
                for display_id, updated_at in fixed_tickets
            ]
        )

    with _client(reviewer_tickets_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get("/reviewer/tickets?category=order_status&limit=100")

    assert response.status_code == 200, response.text
    actual_ids = [item["display_id"] for item in response.json()["items"]]
    assert actual_ids[:3] == [
        "TKT-P512-SORT-003",
        "TKT-P512-SORT-002",
        "TKT-P512-SORT-001",
    ]
