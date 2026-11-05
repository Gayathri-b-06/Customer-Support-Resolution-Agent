"""Loopback restrictions and reset behavior for mock admin controls."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mock_services.app.state import MockState, TicketRecord


def test_admin_controls_accept_loopback_and_reset_all_state(client: TestClient) -> None:
    payment = client.put(
        "/admin/payments/next-behavior", json={"behavior": "accept_pending"}
    )
    shipping = client.put(
        "/admin/shipping/next-behavior", json={"behavior": "unavailable"}
    )
    ticketing = client.put("/admin/ticketing/next-behavior", json={"behavior": "fail"})
    assert payment.status_code == shipping.status_code == ticketing.status_code == 200

    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    state.tickets["TKT-1"] = TicketRecord("TKT-1", "received", None)
    reset = client.post("/admin/reset")
    assert reset.status_code == 200
    assert reset.json() == {"status": "reset"}
    assert state.payment_by_key == {}
    assert state.payment_key_by_reference == {}
    assert state.tickets == {}
    assert state.payment_next.name == "normal"
    assert state.shipping_next.name == "normal"
    assert state.ticketing_next.name == "normal"


def test_admin_controls_reject_non_loopback_requests(mock_app: FastAPI) -> None:
    with TestClient(mock_app, client=("203.0.113.9", 41234)) as remote:
        response = remote.put("/admin/payments/next-behavior", json={"behavior": "fail"})
    assert response.status_code == 403
    assert response.json() == {
        "error": {
            "code": "LOCAL_ONLY",
            "message": "Mock admin controls are available only from this machine.",
        }
    }


def test_health_is_available(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_admin_delay_is_capped_and_invalid_config_does_not_replace_behavior(
    client: TestClient,
) -> None:
    set_existing = client.put(
        "/admin/payments/next-behavior",
        json={"behavior": "delay", "delay_seconds": 0.1},
    )
    assert set_existing.status_code == 200
    too_long = client.put(
        "/admin/payments/next-behavior",
        json={"behavior": "timeout_after_accept", "delay_seconds": 30.1},
    )
    assert too_long.status_code == 422
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert state.payment_next.name == "delay"
    assert state.payment_next.delay_seconds == 0.1


def test_every_service_delay_and_timeout_behavior_uses_the_thirty_second_cap(
    client: TestClient,
) -> None:
    cases = (
        ("/admin/payments/next-behavior", "delay"),
        ("/admin/payments/next-behavior", "timeout_after_accept"),
        ("/admin/shipping/next-behavior", "delay"),
        ("/admin/ticketing/next-behavior", "delay"),
    )
    for path, behavior in cases:
        response = client.put(path, json={"behavior": behavior, "delay_seconds": 30.1})
        assert response.status_code == 422


def test_admin_rejects_delay_for_behavior_that_does_not_use_it(client: TestClient) -> None:
    response = client.put(
        "/admin/payments/next-behavior",
        json={"behavior": "normal", "delay_seconds": 0.1},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_accept_pending_configuration_omits_delay_seconds(client: TestClient) -> None:
    response = client.put(
        "/admin/payments/next-behavior", json={"behavior": "accept_pending"}
    )
    assert response.status_code == 200
    assert response.json() == {"service": "payments", "behavior": "accept_pending"}


def test_behavior_schema_documents_when_delay_seconds_is_allowed(
    client: TestClient,
) -> None:
    schema = client.get("/openapi.json").json()
    description = schema["components"]["schemas"]["BehaviorRequest"]["properties"][
        "delay_seconds"
    ]["description"]
    assert "delay" in description
    assert "timeout_after_accept" in description
    assert "Omit this field" in description


@pytest.mark.parametrize("behavior", ["bogus", "unavailable"])
def test_payment_admin_rejects_unsupported_behaviors(
    client: TestClient, behavior: str
) -> None:
    response = client.put(
        "/admin/payments/next-behavior", json={"behavior": behavior}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


@pytest.mark.parametrize("delay_seconds", [-0.1, 30.1])
def test_payment_admin_rejects_delay_values_outside_the_allowed_range(
    client: TestClient, delay_seconds: float
) -> None:
    response = client.put(
        "/admin/payments/next-behavior",
        json={"behavior": "delay", "delay_seconds": delay_seconds},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


@pytest.mark.parametrize("delay_seconds", [0, 5])
def test_accept_pending_rejects_unused_delay_seconds(
    client: TestClient, delay_seconds: int
) -> None:
    response = client.put(
        "/admin/payments/next-behavior",
        json={"behavior": "accept_pending", "delay_seconds": delay_seconds},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
