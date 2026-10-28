"""Synthetic shipping fixture and one-shot behavior tests."""

from fastapi.testclient import TestClient


def test_shipping_returns_required_seeded_statuses(client: TestClient) -> None:
    assert client.get("/shipping/orders/ORD113").json()["status"] == "processing"
    assert client.get("/shipping/orders/ORD114").json()["status"] == "in_transit"
    assert client.get("/shipping/orders/ORD110").json()["status"] == "delivered"
    assert client.get("/shipping/orders/ORD117").json()["status"] == "delivered"


def test_shipping_unknown_order_is_structured_not_found(client: TestClient) -> None:
    response = client.get("/shipping/orders/ORD999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_shipping_unavailable_is_one_shot(client: TestClient) -> None:
    configured = client.put(
        "/admin/shipping/next-behavior", json={"behavior": "unavailable"}
    )
    assert configured.status_code == 200
    unavailable = client.get("/shipping/orders/ORD113")
    normal = client.get("/shipping/orders/ORD113")
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "SHIPPING_UNAVAILABLE"
    assert normal.status_code == 200
    assert normal.json()["status"] == "processing"


def test_shipping_delay_is_bounded_and_returns_fixture(client: TestClient) -> None:
    configured = client.put(
        "/admin/shipping/next-behavior",
        json={"behavior": "delay", "delay_seconds": 0.01},
    )
    assert configured.status_code == 200
    response = client.get("/shipping/orders/ORD114")
    assert response.status_code == 200
    assert response.json()["status"] == "in_transit"
