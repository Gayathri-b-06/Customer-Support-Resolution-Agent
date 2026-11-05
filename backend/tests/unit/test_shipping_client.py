"""Bounded response handling for the shipping provider client."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from app.clients.errors import (
    ShippingInvalidRequestError,
    ShippingNotFoundError,
    ShippingUnavailableError,
)
from app.clients.models import TrackingResult
from app.clients.shipping_client import ShippingClient

_BODY = {
    "order_reference": "ORD102",
    "status": "delivered",
    "carrier": "Synthetic Parcel",
    "tracking_reference": "MOCK-ORD102",
}


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    sleeps: list[float] | None = None,
    max_retries: int = 2,
) -> ShippingClient:
    return ShippingClient(
        "http://127.0.0.1:8100/shipping",
        1,
        max_retries,
        transport=httpx.MockTransport(handler),
        sleep=(sleeps.append if sleeps is not None else lambda _delay: None),
    )


def test_shipping_result_is_typed_and_ignores_provider_extras() -> None:
    with _client(lambda _request: httpx.Response(200, json={**_BODY, "future": True})) as client:
        result = client.get_tracking("ORD102")
    assert isinstance(result, TrackingResult)
    assert result.order_reference == "ORD102"
    assert result.carrier == "Synthetic Parcel"
    assert result.status == "delivered"
    assert result.tracking_reference == "MOCK-ORD102"
    assert result.estimated_delivery is None
    assert result.events == ()


def test_shipping_rejects_invalid_identifier_before_request() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_BODY)

    with _client(handler) as client, pytest.raises(ShippingInvalidRequestError):
        client.get_tracking("ORD/102")
    assert calls == 0


def test_shipping_404_is_not_retried() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    with _client(handler, max_retries=3) as client:
        with pytest.raises(ShippingNotFoundError):
            client.get_tracking("ORD404")
    assert calls == 1


def test_shipping_503_retries_then_returns_tracking() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503) if calls == 1 else httpx.Response(200, json=_BODY)

    with _client(handler, sleeps=sleeps) as client:
        result = client.get_tracking("ORD102")
    assert result.order_reference == "ORD102"
    assert calls == 2
    assert sleeps == [0.05]


def test_shipping_retry_exhaustion_is_typed_unavailable() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    with _client(handler, max_retries=1) as client:
        with pytest.raises(ShippingUnavailableError) as error:
            client.get_tracking("ORD102")
    assert calls == 2
    assert error.value.retryable is True
