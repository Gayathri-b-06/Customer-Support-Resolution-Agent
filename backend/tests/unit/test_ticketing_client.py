"""Validation and retry behavior for the ticketing provider client."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.clients.errors import (
    TicketingInvalidError,
    TicketingNotFoundError,
    TicketingUnavailableError,
)
from app.clients.models import TicketResult
from app.clients.ticketing_client import TicketingClient
from app.domain.enums import TicketStatus

_BODY = {"display_id": "TKT-102", "status": "resolved", "note": "done"}


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    sleeps: list[float] | None = None,
    max_retries: int = 2,
) -> TicketingClient:
    return TicketingClient(
        "http://127.0.0.1:8100/ticketing",
        1,
        max_retries,
        transport=httpx.MockTransport(handler),
        sleep=(sleeps.append if sleeps is not None else lambda _delay: None),
    )


def test_ticket_update_sends_typed_fields_and_returns_typed_result() -> None:
    observed: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request)
        return httpx.Response(200, json=_BODY)

    with _client(handler) as client:
        result = client.update_ticket_status("TKT-102", TicketStatus.RESOLVED, "done")
    assert isinstance(result, TicketResult)
    assert result.status is TicketStatus.RESOLVED
    assert observed[0].method == "PUT"
    assert observed[0].url.path == "/ticketing/tickets/TKT-102"
    assert observed[0].read() == b'{"status":"resolved","note":"done"}'


@pytest.mark.parametrize("status_code", [400, 422])
def test_invalid_ticket_update_is_never_retried(status_code: int) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code)

    with _client(handler, max_retries=3) as client:
        with pytest.raises(TicketingInvalidError):
            client.update_ticket_status("TKT-102", TicketStatus.RESOLVED)
    assert calls == 1


@pytest.mark.parametrize(
    ("display_id", "status", "note"),
    [
        ("TKT/102", TicketStatus.RESOLVED, None),
        ("TKT-102", "resolved", None),
        ("TKT-102", TicketStatus.RESOLVED, "x" * 4001),
        ("TKT-102", TicketStatus.RESOLVED, "bad\x00note"),
    ],
)
def test_invalid_ticket_update_is_rejected_before_send(
    display_id: str, status: Any, note: str | None
) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_BODY)

    with _client(handler) as client, pytest.raises(TicketingInvalidError):
        client.update_ticket_status(display_id, status, note)
    assert calls == 0


def test_ticketing_404_is_not_retried() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    with _client(handler, max_retries=3) as client:
        with pytest.raises(TicketingNotFoundError):
            client.get_ticket("TKT-404")
    assert calls == 1


def test_ticketing_update_retries_transient_server_error() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503) if calls == 1 else httpx.Response(200, json=_BODY)

    with _client(handler, sleeps=sleeps) as client:
        result = client.update_ticket_status("TKT-102", TicketStatus.RESOLVED, "done")
    assert result.status is TicketStatus.RESOLVED
    assert calls == 2
    assert sleeps == [0.05]


def test_ticketing_retry_exhaustion_is_typed_unavailable() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    with _client(handler, max_retries=1) as client:
        with pytest.raises(TicketingUnavailableError):
            client.get_ticket("TKT-102")
    assert calls == 2
