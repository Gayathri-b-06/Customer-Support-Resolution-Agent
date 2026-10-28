"""Ticket status updates, lookup and injected failure tests."""

from fastapi.testclient import TestClient

from mock_services.app.state import MockState


def test_ticket_put_is_idempotent_and_get_returns_saved_record(client: TestClient) -> None:
    body = {"status": "resolved", "note": "Refund confirmed."}
    first = client.put("/ticketing/tickets/TKT-102", json=body)
    repeated = client.put("/ticketing/tickets/TKT-102", json=body)
    fetched = client.get("/ticketing/tickets/TKT-102")
    assert first.status_code == repeated.status_code == fetched.status_code == 200
    assert first.json() == repeated.json() == fetched.json()
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert len(state.tickets) == 1


def test_different_ticket_update_replaces_the_single_current_record(client: TestClient) -> None:
    client.put("/ticketing/tickets/TKT-102", json={"status": "resolved", "note": "old"})
    updated = client.put(
        "/ticketing/tickets/TKT-102", json={"status": "failed", "note": "new"}
    )
    assert updated.json() == {
        "display_id": "TKT-102",
        "status": "failed",
        "note": "new",
    }
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert len(state.tickets) == 1


def test_ticketing_failure_does_not_save_a_record_and_is_one_shot(client: TestClient) -> None:
    configured = client.put("/admin/ticketing/next-behavior", json={"behavior": "fail"})
    assert configured.status_code == 200
    failed = client.put("/ticketing/tickets/TKT-102", json={"status": "resolved"})
    missing = client.get("/ticketing/tickets/TKT-102")
    next_update = client.put("/ticketing/tickets/TKT-102", json={"status": "resolved"})
    assert failed.status_code == 500
    assert missing.status_code == 404
    assert next_update.status_code == 200


def test_ticketing_delay_is_consumed_by_one_update(client: TestClient) -> None:
    configured = client.put(
        "/admin/ticketing/next-behavior",
        json={"behavior": "delay", "delay_seconds": 0.01},
    )
    assert configured.status_code == 200
    first = client.put("/ticketing/tickets/TKT-102", json={"status": "resolved"})
    second = client.put("/ticketing/tickets/TKT-103", json={"status": "resolved"})
    assert first.status_code == second.status_code == 200
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert state.ticketing_next.name == "normal"


def test_ticketing_rejects_unknown_status_and_extra_fields(client: TestClient) -> None:
    unknown = client.put("/ticketing/tickets/TKT-102", json={"status": "waiting_for_agent"})
    extra = client.put(
        "/ticketing/tickets/TKT-102",
        json={"status": "resolved", "customer_id": "not-accepted"},
    )
    assert unknown.status_code == extra.status_code == 422
    assert unknown.json()["error"]["code"] == extra.json()["error"]["code"] == "INVALID_REQUEST"
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert state.tickets == {}


def test_ticketing_unknown_record_returns_structured_not_found(client: TestClient) -> None:
    response = client.get("/ticketing/tickets/TKT-404")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
