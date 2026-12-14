"""Idempotency, strict request validation and one-shot payment behavior tests."""

import asyncio
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mock_services.app.state import MockState

REFUND_BODY = {
    "order_reference": "ORD102",
    "return_reference": "RET102",
    "amount_minor": 249900,
    "currency": "INR",
}


def _post(
    client: TestClient, key: str = "refund-102", body: dict[str, object] | None = None
) -> httpx.Response:
    return cast(
        httpx.Response,
        client.post(
            "/payments/refunds",
            headers={"Idempotency-Key": key},
            json=REFUND_BODY if body is None else body,
        ),
    )


def test_payment_create_replay_payload_conflict_and_lookups(client: TestClient) -> None:
    first = _post(client)
    replay = _post(client)
    assert first.status_code == replay.status_code == 200
    assert first.json() == replay.json()
    assert first.json()["status"] == "confirmed"
    provider_reference = first.json()["provider_reference"]
    assert client.get("/payments/refunds/by-key/refund-102").json() == first.json()
    assert (
        client.get(f"/payments/refunds/by-reference/{provider_reference}").json()
        == first.json()
    )

    different = _post(client, body={**REFUND_BODY, "amount_minor": 100})
    assert different.status_code == 409
    assert different.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert len(state.payment_by_key) == 1
    assert len(state.payment_key_by_reference) == 1


def test_payment_payload_comparison_uses_parsed_values(client: TestClient) -> None:
    first = _post(client)
    reordered_json = client.post(
        "/payments/refunds",
        headers={"Idempotency-Key": "refund-102", "Content-Type": "application/json"},
        content=(
            '{\n "currency": "INR", "amount_minor": 249900, '
            '"return_reference": "RET102", "order_reference": "ORD102" }'
        ),
    )
    assert reordered_json.status_code == 200
    assert reordered_json.json() == first.json()
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert len(state.payment_by_key) == 1


@pytest.mark.parametrize(
    "bad_body",
    [
        {**REFUND_BODY, "amount_minor": 0},
        {**REFUND_BODY, "amount_minor": 1.5},
        {**REFUND_BODY, "amount_minor": True},
        {**REFUND_BODY, "amount_minor": "249900"},
        {**REFUND_BODY, "extra": "forbidden"},
    ],
)
def test_payment_rejects_invalid_request_without_saving(
    client: TestClient, bad_body: dict[str, object]
) -> None:
    response = _post(client, body=bad_body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert state.payment_by_key == {}


def test_invalid_body_does_not_consume_payment_fault(client: TestClient) -> None:
    configured = client.put("/admin/payments/next-behavior", json={"behavior": "fail"})
    assert configured.status_code == 200
    invalid = _post(client, body={**REFUND_BODY, "amount_minor": 10.0})
    assert invalid.status_code == 422

    rejected = _post(client)
    normal = _post(client, key="refund-103")
    assert rejected.json()["status"] == "rejected"
    assert normal.json()["status"] == "confirmed"


def test_invalid_idempotency_key_does_not_consume_payment_fault(client: TestClient) -> None:
    configured = client.put("/admin/payments/next-behavior", json={"behavior": "fail"})
    assert configured.status_code == 200
    invalid = client.post(
        "/payments/refunds",
        headers={"Idempotency-Key": "bad key"},
        json=REFUND_BODY,
    )
    assert invalid.status_code == 422
    assert _post(client).json()["status"] == "rejected"


def test_payment_idempotency_key_character_set_and_length(client: TestClient) -> None:
    accepted = _post(client, key="Az09._:-" * 16)
    rejected = _post(client, key="x" * 129)
    assert accepted.status_code == 200
    assert rejected.status_code == 422


def test_payment_same_key_is_one_operation_for_fifty_concurrent_posts(mock_app: FastAPI) -> None:
    async def run_concurrent() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=mock_app, client=("127.0.0.1", 41234))
        async with httpx.AsyncClient(transport=transport, base_url="http://mock") as client:
            return await asyncio.gather(
                *(
                    client.post(
                        "/payments/refunds",
                        headers={"Idempotency-Key": "shared-concurrent-key"},
                        json=REFUND_BODY,
                    )
                    for _ in range(50)
                )
            )

    responses = asyncio.run(run_concurrent())
    assert all(response.status_code == 200 for response in responses)
    assert len({response.json()["provider_reference"] for response in responses}) == 1
    state: MockState = mock_app.state.mock_state
    assert len(state.payment_by_key) == 1


def test_payment_fail_is_a_saved_rejected_answer_and_stable_on_replay(
    client: TestClient,
) -> None:
    assert client.put("/admin/payments/next-behavior", json={"behavior": "fail"}).status_code == 200
    failed = _post(client)
    replay = _post(client)
    assert failed.status_code == replay.status_code == 200
    assert failed.json() == replay.json()
    assert failed.json()["status"] == "rejected"


def test_fail_fault_is_consumed_by_confirmed_replay_and_next_post_is_normal(
    client: TestClient,
) -> None:
    confirmed = _post(client)
    assert client.put("/admin/payments/next-behavior", json={"behavior": "fail"}).status_code == 200
    replay = _post(client)
    next_operation = _post(client, key="refund-next")
    assert replay.json() == confirmed.json()
    assert replay.json()["status"] == "confirmed"
    assert next_operation.json()["status"] == "confirmed"
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert len(state.payment_by_key) == 2


def test_accept_pending_flips_only_on_first_get_lookup(client: TestClient) -> None:
    configured = client.put(
        "/admin/payments/next-behavior", json={"behavior": "accept_pending"}
    )
    assert configured.status_code == 200
    accepted = _post(client)
    assert accepted.json()["status"] == "accepted"

    # I change accepted to confirmed only on the first explicit provider lookup.
    looked_up = client.get("/payments/refunds/by-key/refund-102")
    assert looked_up.json()["status"] == "confirmed"
    provider_reference = accepted.json()["provider_reference"]
    second_lookup = client.get(f"/payments/refunds/by-reference/{provider_reference}")
    assert second_lookup.json()["status"] == "confirmed"
    assert _post(client).json()["status"] == "confirmed"

    assert client.put(
        "/admin/payments/next-behavior", json={"behavior": "accept_pending"}
    ).status_code == 200
    accepted_by_second_key = _post(client, key="refund-103")
    assert accepted_by_second_key.json()["status"] == "accepted"
    second_reference = accepted_by_second_key.json()["provider_reference"]
    assert (
        client.get(f"/payments/refunds/by-reference/{second_reference}").json()["status"]
        == "confirmed"
    )


def test_timeout_after_accept_confirms_on_lookup_and_replay_reuses_operation(
    mock_app: FastAPI,
) -> None:
    async def run_timeout_and_retry() -> tuple[httpx.Response, httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=mock_app, client=("127.0.0.1", 41234))
        async with httpx.AsyncClient(transport=transport, base_url="http://mock") as client:
            await client.post("/admin/reset")
            await client.put(
                "/admin/payments/next-behavior",
                json={"behavior": "timeout_after_accept", "delay_seconds": 0.5},
            )
            try:
                await asyncio.wait_for(
                    client.post(
                        "/payments/refunds",
                        headers={"Idempotency-Key": "demo-c-key"},
                        json=REFUND_BODY,
                    ),
                    timeout=0.02,
                )
            except TimeoutError:
                pass
            first_lookup = await client.get("/payments/refunds/by-key/demo-c-key")
            retry = await client.post(
                "/payments/refunds",
                headers={"Idempotency-Key": "demo-c-key"},
                json=REFUND_BODY,
            )
            return first_lookup, retry, await client.get(
                f"/payments/refunds/by-reference/{first_lookup.json()['provider_reference']}"
            )

    lookup, retry, ref_lookup = asyncio.run(run_timeout_and_retry())
    assert lookup.status_code == retry.status_code == ref_lookup.status_code == 200
    assert lookup.json()["status"] == "confirmed"
    assert retry.json() == lookup.json()
    assert ref_lookup.json()["status"] == "confirmed"
    state: MockState = mock_app.state.mock_state
    assert len(state.payment_by_key) == 1
    assert len(state.payment_key_by_reference) == 1


def test_payment_delay_behavior_is_consumed_by_one_post(client: TestClient) -> None:
    first = _post(client)
    assert client.put(
        "/admin/payments/next-behavior", json={"behavior": "delay", "delay_seconds": 0.01}
    ).status_code == 200
    replay = _post(client)
    assert replay.json() == first.json()
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert state.payment_next.name == "normal"


def test_get_lookup_does_not_consume_a_payment_fault(client: TestClient) -> None:
    confirmed = _post(client)
    configured = client.put("/admin/payments/next-behavior", json={"behavior": "fail"})
    assert configured.status_code == 200
    lookup = client.get("/payments/refunds/by-key/refund-102")
    assert lookup.json() == confirmed.json()
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert state.payment_next.name == "fail"
    assert _post(client, key="refund-next").json()["status"] == "rejected"


def test_payment_missing_lookups_use_structured_not_found(client: TestClient) -> None:
    by_key = client.get("/payments/refunds/by-key/missing-key")
    by_reference = client.get("/payments/refunds/by-reference/missing-reference")
    assert by_key.status_code == by_reference.status_code == 404
    assert by_key.json() == by_reference.json()


def test_timeout_after_accept_replay_is_idempotent_and_accept_pending_is_unchanged(
    client: TestClient,
) -> None:
    assert client.put(
        "/admin/payments/next-behavior",
        json={"behavior": "timeout_after_accept", "delay_seconds": 0.01},
    ).status_code == 200
    uncertain = _post(client)
    assert uncertain.json()["status"] == "accepted"
    replay_before_lookup = _post(client)
    assert replay_before_lookup.json() == uncertain.json()
    key_lookup = client.get("/payments/refunds/by-key/refund-102")
    assert key_lookup.json()["status"] == "confirmed"
    replay_after_lookup = _post(client)
    assert replay_after_lookup.json() == key_lookup.json()

    assert client.put(
        "/admin/payments/next-behavior", json={"behavior": "accept_pending"}
    ).status_code == 200
    accepted_pending = _post(client, key="refund-103")
    assert accepted_pending.json()["status"] == "accepted"
    assert (
        client.get("/payments/refunds/by-key/refund-103").json()["status"]
        == "confirmed"
    )
    state: MockState = client.app.state.mock_state  # type: ignore[attr-defined]
    assert len(state.payment_by_key) == 2
    assert len(state.payment_key_by_reference) == 2


def test_payment_schema_and_errors_never_echo_invalid_payload(client: TestClient) -> None:
    secret_marker = "synthetic-private-marker"
    response = client.post(
        "/payments/refunds",
        headers={"Idempotency-Key": "key-1"},
        json={**REFUND_BODY, "unexpected": secret_marker},
    )
    assert response.status_code == 422
    assert secret_marker not in response.text
