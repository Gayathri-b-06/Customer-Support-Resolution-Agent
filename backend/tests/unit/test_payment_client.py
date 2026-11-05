"""Failure classification and safety tests for the payment provider client."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.clients.errors import (
    PaymentIdempotencyConflictError,
    PaymentLookupNotFoundError,
    PaymentLookupUnavailableError,
    PaymentOutcomeUnknownError,
    PaymentRequestInvalidError,
    PaymentRequestNotSentError,
)
from app.clients.http import MAX_RESPONSE_BODY_BYTES
from app.clients.models import RefundStatus
from app.clients.payment_client import PaymentClient

_BASE_URL = "http://127.0.0.1:8100/payments"
_REFUND_JSON = {
    "provider_reference": "mock_refund_abc123",
    "order_reference": "ORD102",
    "return_reference": "RET102",
    "amount_minor": 249900,
    "currency": "INR",
    "status": "confirmed",
}


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    max_retries: int = 2,
    sleeps: list[float] | None = None,
) -> PaymentClient:
    return PaymentClient(
        _BASE_URL,
        1,
        max_retries,
        transport=httpx.MockTransport(handler),
        sleep=(sleeps.append if sleeps is not None else lambda _delay: None),
    )


def test_create_refund_validates_and_sends_the_exact_idempotent_request() -> None:
    observed: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request)
        return httpx.Response(200, json=_REFUND_JSON)

    with _client(handler) as client:
        result = client.create_refund("key-1:stable", "ORD102", "RET102", 249900, "INR")

    assert result.provider_reference == "mock_refund_abc123"
    assert result.status is RefundStatus.CONFIRMED
    assert result.amount_minor == 249900
    assert observed[0].method == "POST"
    assert observed[0].url.path == "/payments/refunds"
    assert observed[0].headers["Idempotency-Key"] == "key-1:stable"
    assert observed[0].read() == (
        b'{"order_reference":"ORD102","return_reference":"RET102",'
        b'"amount_minor":249900,"currency":"INR"}'
    )


@pytest.mark.parametrize(
    ("key", "order", "return_ref", "amount", "currency"),
    [
        ("bad key", "ORD102", "RET102", 1, "INR"),
        ("k", "bad/order", "RET102", 1, "INR"),
        ("k", "ORD102", "RET102", 0, "INR"),
        ("k", "ORD102", "RET102", True, "INR"),
        ("k", "ORD102", "RET102", 1, "USD"),
    ],
)
def test_invalid_create_refund_is_rejected_before_http_send(
    key: str, order: str, return_ref: str, amount: Any, currency: str
) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_REFUND_JSON)

    with _client(handler) as client, pytest.raises(PaymentRequestInvalidError):
        client.create_refund(key, order, return_ref, amount, currency)
    assert calls == 0


@pytest.mark.parametrize("status_code", [400, 422])
def test_payment_400_and_422_are_definite_request_rejections(status_code: int) -> None:
    with _client(lambda _request: httpx.Response(status_code)) as client:
        with pytest.raises(PaymentRequestInvalidError):
            client.create_refund("k", "ORD102", "RET102", 1, "INR")


def test_payment_409_is_a_key_conflict() -> None:
    with _client(lambda _request: httpx.Response(409)) as client:
        with pytest.raises(PaymentIdempotencyConflictError):
            client.create_refund("k", "ORD102", "RET102", 1, "INR")


@pytest.mark.parametrize("status_code", [302, 404, 418, 500, 503])
def test_other_create_refund_statuses_are_unknown_and_never_retried(
    status_code: int,
) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code)

    with _client(handler, max_retries=3) as client:
        with pytest.raises(PaymentOutcomeUnknownError):
            client.create_refund("k", "ORD102", "RET102", 1, "INR")
    assert calls == 1


def test_create_refund_oversized_response_means_outcome_unknown() -> None:
    with _client(
        lambda _request: httpx.Response(200, content=b"x" * (MAX_RESPONSE_BODY_BYTES + 1))
    ) as client:
        with pytest.raises(PaymentOutcomeUnknownError):
            client.create_refund("k", "ORD102", "RET102", 1, "INR")


def test_mismatched_provider_echo_means_outcome_unknown() -> None:
    bad_body = {**_REFUND_JSON, "order_reference": "ORD999"}
    with _client(lambda _request: httpx.Response(200, json=bad_body)) as client:
        with pytest.raises(PaymentOutcomeUnknownError):
            client.create_refund("k", "ORD102", "RET102", 249900, "INR")


def test_payment_errors_do_not_log_request_keys_or_provider_bodies(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_key = "private-idempotency-key"
    secret_body = "private-provider-response"
    with _client(
        lambda _request: httpx.Response(500, content=secret_body.encode("utf-8"))
    ) as client:
        with pytest.raises(PaymentOutcomeUnknownError):
            client.create_refund(secret_key, "ORD102", "RET102", 1, "INR")
    assert secret_key not in caplog.text
    assert secret_body not in caplog.text


@pytest.mark.parametrize(
    "transport_error",
    [httpx.ConnectError("synthetic refusal"), httpx.ConnectTimeout("synthetic timeout")],
)
def test_connection_failure_means_payment_was_not_sent(
    transport_error: httpx.TransportError,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise transport_error

    with _client(handler) as client:
        with pytest.raises(PaymentRequestNotSentError) as error:
            client.create_refund("k", "ORD102", "RET102", 1, "INR")
    assert error.value.retryable is True


def test_lookup_retries_transient_responses_with_short_injected_backoff() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(503)
        return httpx.Response(200, json=_REFUND_JSON)

    with _client(handler, sleeps=sleeps) as client:
        result = client.get_refund_by_key("safe-key")
    assert calls == 3
    assert sleeps == [0.05, 0.1]
    assert result.provider_reference == "mock_refund_abc123"


def test_lookup_retry_count_is_capped_and_exhaustion_is_retryable_unavailable() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    with _client(handler, max_retries=99, sleeps=sleeps) as client:
        with pytest.raises(PaymentLookupUnavailableError) as error:
            client.get_refund_by_key("safe-key")
    assert calls == 4
    assert sleeps == [0.05, 0.1, 0.2]
    assert error.value.code == "PAYMENT_LOOKUP_UNAVAILABLE"
    assert error.value.retryable is True


def test_missing_payment_lookup_is_not_retried() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    with _client(handler, max_retries=3) as client:
        with pytest.raises(PaymentLookupNotFoundError):
            client.get_refund_by_key("safe-key")
    assert calls == 1


def test_lookup_retries_invalid_json_then_raises_unavailable() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=b"not-json")

    with _client(handler, max_retries=1, sleeps=sleeps) as client:
        with pytest.raises(PaymentLookupUnavailableError):
            client.get_refund_by_key("safe-key")
    assert calls == 2
    assert sleeps == [0.05]


def test_ping_uses_only_service_origin_and_has_no_payment_key() -> None:
    observed: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request)
        return httpx.Response(200)

    with PaymentClient(
        "http://127.0.0.1:8100/payments/nested",
        1,
        0,
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.ping() is True

    assert observed[0].url.path == "/health"
    assert "Idempotency-Key" not in observed[0].headers
