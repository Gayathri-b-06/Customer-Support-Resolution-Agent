from __future__ import annotations

import socket
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import Connection
from sqlalchemy.orm import Session, make_transient_to_detached
from sqlalchemy.orm.attributes import set_committed_value

from app.config import Settings
from app.db.models.models import Ticket
from app.domain.enums import TicketStatus
from evals.result_writer import AssertionCode
from evals.run_evals import (
    PILOT_REVIEW_CASE_IDS,
    DropPaymentPostResponseTransport,
    DropPostResponseControl,
    TicketStatusCheckpoints,
    guarded_runtime_settings,
    local_payment_mock,
    synthetic_settings,
)
from evals.scenario_setup import prepare_order_status_ticket_fixture


class _FixtureResult:
    def __init__(self, row: object | None) -> None:
        self.row = row

    def one_or_none(self) -> object | None:
        return self.row


class _FixtureConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: object, _parameters: object = None) -> _FixtureResult:
        sql = str(statement)
        self.statements.append(sql)
        if "SELECT ticket.customer_id" in sql:
            return _FixtureResult(SimpleNamespace(customer_id=uuid4(), order_id=uuid4()))
        return _FixtureResult(None)


class _FakeSession:
    def __init__(self, dirty: tuple[Ticket, ...]) -> None:
        self.dirty = dirty


def _changed_ticket(ticket_id: UUID, old: str, new: str) -> Ticket:
    ticket = Ticket(
        id=ticket_id,
        display_id="TKT-SYNTHETIC",
        customer_id=uuid4(),
        order_id=uuid4(),
        category="refund_request",
        status=old,
        summary="synthetic",
    )
    make_transient_to_detached(ticket)
    set_committed_value(ticket, "status", old)
    ticket.status = new
    return ticket


def test_order_status_fixture_inserts_received_and_never_updates_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import evals.scenario_setup as scenario_setup

    monkeypatch.setattr(scenario_setup, "assert_guarded_database", lambda *_args: None)
    connection = _FixtureConnection()
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr("postgresql+psycopg://fake:fake@127.0.0.1:5432/csra_dev"),
        test_database_url=SecretStr("postgresql+psycopg://fake:fake@127.0.0.1:5432/csra_test"),
        jwt_secret=SecretStr("synthetic-eval-fixture-secret-" + "x" * 40),
        jwt_expiry_minutes=60,
        evidence_dir=Path("synthetic-eval-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )

    prepare_order_status_ticket_fixture(
        cast(Connection, connection),
        settings,
        datetime(2026, 11, 23, tzinfo=UTC),
    )

    assert any("DELETE FROM app.tickets" in statement for statement in connection.statements)
    inserts = [
        statement
        for statement in connection.statements
        if "INSERT INTO app.tickets" in statement
    ]
    assert len(inserts) == 1
    insert = inserts[0]
    assert "'received'" in insert
    assert "'order_status'" in insert
    assert not any("UPDATE app.tickets" in statement for statement in connection.statements)


def test_checkpoint_listener_ignores_ticket_updated_outside_current_case() -> None:
    case_ticket_id = uuid4()
    another_ticket_id = uuid4()
    listener = TicketStatusCheckpoints(case_ticket_id)

    listener.after_flush(
        cast(Session, _FakeSession((_changed_ticket(another_ticket_id, "received", "resolved"),))),
        object(),
    )
    listener.after_flush(
        cast(
            Session,
            _FakeSession(
                (_changed_ticket(case_ticket_id, "received", "investigating"),)
            ),
        ),
        object(),
    )

    assert listener.values == [TicketStatus.INVESTIGATING]


def test_response_drop_transport_drops_post_after_mock_accepts_it() -> None:
    requests: list[str] = []
    control = DropPostResponseControl(enabled=True)
    transport = DropPaymentPostResponseTransport(control)

    def response(request: httpx.Request) -> httpx.Response:
        requests.append(request.method)
        return httpx.Response(200, request=request, json={"status": "synthetic accepted"})

    transport._inner.close()
    transport._inner = httpx.MockTransport(response)
    try:
        request = httpx.Request("POST", "http://127.0.0.1:9000/payments/refunds")
        with pytest.raises(httpx.ReadTimeout):
            transport.handle_request(request)

        get_response = transport.handle_request(
            httpx.Request("GET", "http://127.0.0.1:9000/payments/refunds/by-key/synthetic")
        )
        assert get_response.status_code == 200
        assert requests == ["POST", "GET"]
        assert not control.consume()
    finally:
        transport.close()


def test_local_payment_mock_is_loopback_only_and_always_stops() -> None:
    with local_payment_mock() as mock:
        assert mock.server.started
        assert mock.listener.getsockname()[0] == "127.0.0.1"
        with httpx.Client(trust_env=False, timeout=3) as client:
            response = client.get(f"http://127.0.0.1:{mock.port}/health")
        assert response.status_code == 200
        thread = mock.thread
        listener = mock.listener

    assert not thread.is_alive()
    assert listener.fileno() == -1


def test_local_payment_mock_stops_even_when_a_case_raises() -> None:
    thread: threading.Thread | None = None
    listener: socket.socket | None = None
    with pytest.raises(RuntimeError, match="synthetic case failure"):
        with local_payment_mock() as mock:
            thread = mock.thread
            listener = mock.listener
            raise RuntimeError("synthetic case failure")

    assert thread is not None and not thread.is_alive()
    assert listener is not None and listener.fileno() == -1


def test_unexpected_exception_is_a_fixed_assertion_code() -> None:
    assert AssertionCode.UNEXPECTED_EXCEPTION.value == "unexpected_exception"


def test_both_eligible_pilot_cases_require_the_real_reviewer_service() -> None:
    assert PILOT_REVIEW_CASE_IDS == frozenset({"EV-ER-01", "EV-API-05"})


def test_workflow_runtime_settings_use_only_the_guarded_test_database() -> None:
    settings = synthetic_settings(
        "postgresql+psycopg://synthetic:fake@127.0.0.1:5432/csra_test",
        payment_port=8100,
    )

    runner_settings = guarded_runtime_settings(settings)

    assert runner_settings.database_url == settings.test_database_url
    assert runner_settings.database_url != settings.database_url
