"""Real-PostgreSQL tests for the repeatable synthetic seed dataset."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text

from app.services.auth_service import verify_password
from scripts.seed_data import KOLKATA, SEED_PEOPLE, build_seed_orders, seed_data

pytestmark = pytest.mark.integration

FIXED_REFERENCE = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)


def _seed(engine: Engine, reference_time: datetime = FIXED_REFERENCE) -> None:
    with engine.begin() as connection:
        seed_data(connection, reference_time)


def test_seed_data_creates_the_expected_fake_accounts_and_rows(migrated_engine: Engine) -> None:
    _seed(migrated_engine)

    with migrated_engine.connect() as connection:
        user_count = connection.execute(text("SELECT count(*) FROM app.users")).scalar_one()
        customer_count = connection.execute(text("SELECT count(*) FROM app.customers")).scalar_one()
        order_count = connection.execute(text("SELECT count(*) FROM app.orders")).scalar_one()
        ticket_count = connection.execute(text("SELECT count(*) FROM app.tickets")).scalar_one()
        financial_count = connection.execute(
            text(
                "SELECT (SELECT count(*) FROM app.refund_operations) "
                "+ (SELECT count(*) FROM app.action_proposals) "
                "+ (SELECT count(*) FROM app.approvals) "
                "+ (SELECT count(*) FROM app.workflow_runs)"
            )
        ).scalar_one()

    assert (user_count, customer_count, order_count, ticket_count, financial_count) == (
        3,
        2,
        16,
        16,
        0,
    )


def test_seed_data_is_repeatable_without_refreshing_existing_dates(migrated_engine: Engine) -> None:
    _seed(migrated_engine)
    with migrated_engine.connect() as connection:
        first_counts = tuple(
            connection.execute(text(f"SELECT count(*) FROM app.{table_name}")).scalar_one()
            for table_name in ("users", "customers", "orders", "order_items", "returns", "tickets")
        )
        first_date = connection.execute(
            text("SELECT delivered_at FROM app.orders WHERE display_id = 'ORD102'")
        ).scalar_one()

    _seed(migrated_engine, FIXED_REFERENCE + timedelta(days=30))
    with migrated_engine.connect() as connection:
        second_counts = tuple(
            connection.execute(text(f"SELECT count(*) FROM app.{table_name}")).scalar_one()
            for table_name in ("users", "customers", "orders", "order_items", "returns", "tickets")
        )
        second_date = connection.execute(
            text("SELECT delivered_at FROM app.orders WHERE display_id = 'ORD102'")
        ).scalar_one()

    assert second_counts == first_counts
    assert second_date == first_date


def test_seed_dates_cover_calendar_and_exact_timestamp_boundaries(migrated_engine: Engine) -> None:
    _seed(migrated_engine)

    with migrated_engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT orders.display_id, orders.delivered_at, returns.requested_at,
                       tickets.created_at
                FROM app.orders
                LEFT JOIN app.returns ON returns.order_id = orders.id
                LEFT JOIN app.tickets ON tickets.order_id = orders.id
                WHERE orders.display_id IN ('ORD102', 'ORD103', 'ORD110', 'ORD111', 'ORD112')
                """
            )
        ).mappings().all()

    by_display_id = {row["display_id"]: row for row in rows}
    for display_id, expected_days in (("ORD102", 7), ("ORD103", 8)):
        row = by_display_id[display_id]
        delivered_date = row["delivered_at"].astimezone(KOLKATA).date()
        requested_date = row["requested_at"].astimezone(KOLKATA).date()
        assert delivered_date + timedelta(days=expected_days) == requested_date
    for display_id, expected_offset in (("ORD110", 47), ("ORD111", 48), ("ORD112", 48)):
        row = by_display_id[display_id]
        offset = row["created_at"] - row["delivered_at"]
        if display_id == "ORD112":
            assert offset == timedelta(hours=48, minutes=1)
        else:
            assert offset == timedelta(hours=expected_offset)


def test_seed_calendar_dates_do_not_flip_near_kolkata_midnight() -> None:
    scenarios = build_seed_orders(FIXED_REFERENCE)
    rows = {row.display_id: row for row in scenarios}

    for display_id, expected_days in (("ORD102", 7), ("ORD103", 8)):
        row = rows[display_id]
        assert row.delivered_at is not None
        assert row.requested_at is not None
        delivered_date = row.delivered_at.astimezone(KOLKATA).date()
        requested_date = row.requested_at.astimezone(KOLKATA).date()
        assert delivered_date + timedelta(days=expected_days) == requested_date


def test_seed_preserves_amounts_roles_password_hashes_and_customer_separation(
    migrated_engine: Engine,
) -> None:
    _seed(migrated_engine)

    with migrated_engine.connect() as connection:
        invalid_sums = connection.execute(
            text(
                """
                SELECT orders.display_id
                FROM app.orders
                JOIN app.order_items ON order_items.order_id = orders.id
                GROUP BY orders.id, orders.display_id, orders.paid_amount_minor
                HAVING sum(order_items.paid_amount_minor) <> orders.paid_amount_minor
                """
            )
        ).scalars().all()
        users = connection.execute(
            text("SELECT email, password_hash, role FROM app.users ORDER BY email")
        ).mappings().all()
        second_customer_order_count = connection.execute(
            text(
                """
                SELECT count(*)
                FROM app.orders
                JOIN app.customers ON customers.id = orders.customer_id
                JOIN app.users ON users.id = customers.user_id
                WHERE users.email = 'bharat.customer@example.test'
                """
            )
        ).scalar_one()

    expected_people = {person.email: person for person in SEED_PEOPLE}
    assert invalid_sums == []
    assert {row["email"] for row in users} == set(expected_people)
    for row in users:
        person = expected_people[row["email"]]
        assert row["role"] == person.role
        assert row["password_hash"] != person.password
        assert verify_password(person.password, row["password_hash"])
    assert second_customer_order_count == 1
