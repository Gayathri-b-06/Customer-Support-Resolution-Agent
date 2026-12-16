"""Keep plain mock fixtures aligned with the backend's synthetic seed and enums."""

import json
from datetime import UTC, datetime
from pathlib import Path

from app.domain.enums import TicketStatus
from scripts.seed_data import build_seed_orders

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def test_mock_shipping_fixture_matches_every_seeded_order_status() -> None:
    fixture_path = PROJECT_ROOT / "mock_services" / "app" / "shipping" / "fixtures.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    fixture_orders = data["orders"]
    fixture_statuses = {
        row["order_reference"]: row["status"] for row in fixture_orders
    }
    seeded_orders = build_seed_orders(datetime(2026, 10, 28, 12, tzinfo=UTC))
    expected_statuses = {order.display_id: order.shipment_status for order in seeded_orders}
    assert len(fixture_statuses) == len(fixture_orders)
    assert set(expected_statuses).issubset(fixture_statuses)
    assert {key: fixture_statuses[key] for key in expected_statuses} == expected_statuses
    assert set(fixture_statuses) - set(expected_statuses) == {
        "ORD-DEMO-1",
        "ORD-DEMO-2",
        "ORD-DEMO-3",
    }


def test_mock_ticket_status_data_matches_backend_enum() -> None:
    statuses_path = (
        PROJECT_ROOT / "mock_services" / "app" / "ticketing" / "ticket_statuses.json"
    )
    mock_statuses: list[str] = json.loads(statuses_path.read_text(encoding="utf-8"))
    assert mock_statuses == [status.value for status in TicketStatus]
