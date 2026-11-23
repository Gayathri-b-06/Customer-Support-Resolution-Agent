"""Guarded PostgreSQL tests for customer ticket messages."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Generator, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response as HttpxResponse
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_clock, get_db_session
from app.config import Settings
from app.db.models.models import Customer, Message, Ticket, User
from app.db.repositories import message_repository
from app.domain.clock import FixedClock
from app.domain.enums import MessageSenderRole, TicketStatus
from app.services import message_service
from scripts.seed_data import seed_data
from tests.app_support import build_test_app

pytestmark = pytest.mark.integration

FIXED_NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
FIXED_CLOCK = FixedClock(FIXED_NOW)
TEST_SECRET = "P1-11-synthetic-test-secret-" + "q" * 48
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@localhost:5432/messages_test"
CUSTOMER_A_EMAIL = "ananya.customer@example.test"
CUSTOMER_A_PASSWORD = "FakeCustomerOne!2026"
CUSTOMER_B_EMAIL = "bharat.customer@example.test"
CUSTOMER_B_PASSWORD = "FakeCustomerTwo!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"
UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


@pytest.fixture
def seeded_messages_engine(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_NOW)
    return migrated_engine


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(UNUSED_DATABASE_URL),
        test_database_url=SecretStr(UNUSED_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-evidence"),
        payment_service_url="http://localhost:8100/payments",
        shipping_service_url="http://localhost:8100/shipping",
        ticketing_service_url="http://localhost:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _client(engine: Engine, clock: FixedClock = FIXED_CLOCK) -> TestClient:
    app = build_test_app()

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = _test_settings
    app.dependency_overrides[get_clock] = lambda: clock
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def messages_client(seeded_messages_engine: Engine) -> Generator[TestClient, None, None]:
    with _client(seeded_messages_engine) as client:
        yield client


def _login(client: TestClient, email: str, password: str) -> HttpxResponse:
    return cast(
        HttpxResponse,
        client.post("/auth/login", json={"email": email, "password": password}),
    )


def _message_count(engine: Engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Message)) or 0


def _ticket_values(engine: Engine, display_id: str) -> tuple[datetime, str, UUID]:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == display_id))
        assert ticket is not None
        return ticket.updated_at, ticket.status, ticket.id


def _add_seed_message(
    engine: Engine,
    ticket_display_id: str,
    body: str,
    created_at: datetime,
    sender_role: MessageSenderRole = MessageSenderRole.CUSTOMER,
) -> UUID:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_display_id))
        assert ticket is not None
        message = Message(
            ticket_id=ticket.id,
            sender_role=sender_role.value,
            body=body,
            created_at=created_at,
        )
        session.add(message)
        session.commit()
        return message.id


class _ResponseLike(Protocol):
    @property
    def status_code(self) -> int: ...

    @property
    def content(self) -> bytes: ...

    @property
    def headers(self) -> object: ...


def _not_found_signature(response: _ResponseLike) -> tuple[int, bytes, str | None]:
    headers = cast(Mapping[str, str], response.headers)
    return response.status_code, response.content, headers.get("content-type")


def test_owner_reads_empty_and_seeded_conversations_oldest_first(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    empty = messages_client.get("/tickets/TKT-115/messages")
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 0
    assert empty.json()["limit"] == 200

    older = FIXED_NOW - timedelta(minutes=2)
    newer = FIXED_NOW - timedelta(minutes=1)
    old_id = _add_seed_message(seeded_messages_engine, "TKT-102", "earlier", older)
    new_id = _add_seed_message(seeded_messages_engine, "TKT-102", "later", newer)
    response = messages_client.get("/tickets/TKT-102/messages")
    assert response.status_code == 200
    results = response.json()["items"]
    assert [item["body"] for item in results] == ["earlier", "later"]
    assert [item["id"] for item in results] == [str(old_id), str(new_id)]
    assert set(results[0]) == {
        "id",
        "sender_role",
        "body",
        "card_type",
        "card_payload",
        "attachment_id",
        "created_at",
    }


def test_owner_posts_trimmed_message_with_clock_and_ticket_timestamp(
    messages_client: TestClient, seeded_messages_engine: Engine
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    original_updated_at, original_status, _ticket_id = _ticket_values(
        seeded_messages_engine, "TKT-102"
    )
    response = messages_client.post(
        "/tickets/TKT-102/messages", json={"body": "  new message   "}
    )
    assert response.status_code == 201
    created = response.json()
    assert created["sender_role"] == MessageSenderRole.CUSTOMER.value
    assert created["body"] == "new message"
    assert datetime.fromisoformat(created["created_at"]) == FIXED_NOW
    assert datetime.fromisoformat(created["created_at"]) >= original_updated_at
    listed = messages_client.get("/tickets/TKT-102/messages")
    assert listed.status_code == 200
    assert listed.json()["items"][-1]["body"] == "new message"
    updated_at, status_value, _ = _ticket_values(seeded_messages_engine, "TKT-102")
    assert updated_at == FIXED_NOW
    assert status_value == original_status


def test_ticket_updated_at_only_moves_forward_and_other_tickets_are_untouched(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    other_before, other_status, _ = _ticket_values(seeded_messages_engine, "TKT-103")
    later = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
    earlier = later - timedelta(minutes=10)
    cast(FastAPI, messages_client.app).dependency_overrides[get_clock] = lambda: FixedClock(
        later
    )
    first = messages_client.post("/tickets/TKT-102/messages", json={"body": "later clock"})
    assert first.status_code == 201
    first_updated_at, _, _ = _ticket_values(seeded_messages_engine, "TKT-102")
    assert first_updated_at == later

    cast(FastAPI, messages_client.app).dependency_overrides[get_clock] = lambda: FixedClock(
        earlier
    )
    second = messages_client.post("/tickets/TKT-102/messages", json={"body": "earlier clock"})
    assert second.status_code == 201
    second_updated_at, _, _ = _ticket_values(seeded_messages_engine, "TKT-102")
    assert datetime.fromisoformat(second.json()["created_at"]) == earlier
    assert second_updated_at == later
    other_after, other_status_after, _ = _ticket_values(seeded_messages_engine, "TKT-103")
    assert other_after == other_before
    assert other_status_after == other_status


def test_customer_can_post_in_received_resolved_not_eligible_and_escalated_statuses(
    messages_client: TestClient, seeded_messages_engine: Engine
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    with Session(seeded_messages_engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        assert ticket is not None
        for status_value in (
            TicketStatus.RECEIVED,
            TicketStatus.RESOLVED,
            TicketStatus.NOT_ELIGIBLE,
            TicketStatus.ESCALATED,
        ):
            ticket.status = status_value.value
            session.commit()
            response = messages_client.post(
                "/tickets/TKT-102/messages", json={"body": status_value.value}
            )
            assert response.status_code == 201
            session.refresh(ticket)
            assert ticket.status == status_value.value


def test_other_customer_and_missing_ticket_share_the_same_404_for_get_and_post(
    messages_client: TestClient,
) -> None:
    assert _login(messages_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    other_get = messages_client.get("/tickets/TKT-102/messages")
    missing_get = messages_client.get("/tickets/TKT-999/messages")
    other_post = messages_client.post(
        "/tickets/TKT-102/messages", json={"body": "must not be saved"}
    )
    missing_post = messages_client.post(
        "/tickets/TKT-999/messages", json={"body": "must not be saved"}
    )
    assert _not_found_signature(other_get) == _not_found_signature(missing_get)
    assert _not_found_signature(other_post) == _not_found_signature(missing_post)
    assert other_get.status_code == other_post.status_code == 404
    assert other_get.json() == other_post.json() == {
        "error": {"code": "not_found", "message": "We couldn't find that."}
    }


def test_message_routes_require_customer_role(
    messages_client: TestClient,
) -> None:
    assert messages_client.get("/tickets/TKT-102/messages").status_code == 401
    assert messages_client.post(
        "/tickets/TKT-102/messages", json={"body": "unauthenticated"}
    ).status_code == 401
    assert _login(messages_client, REVIEWER_EMAIL, REVIEWER_PASSWORD).status_code == 200
    assert messages_client.get("/tickets/TKT-102/messages").status_code == 403
    assert messages_client.post(
        "/tickets/TKT-102/messages", json={"body": "reviewer"}
    ).status_code == 403


@pytest.mark.parametrize("body", ["", "   ", "x" * 4001, "bad\x00body"])
def test_invalid_customer_message_bodies_create_nothing(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
    body: str,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    before = _message_count(seeded_messages_engine)
    response = messages_client.post("/tickets/TKT-102/messages", json={"body": body})
    assert response.status_code == 422
    assert _message_count(seeded_messages_engine) == before


@pytest.mark.parametrize(
    "extra", ["sender_role", "card_type", "card_payload", "ticket_id", "customer_id"]
)
def test_customer_cannot_set_internal_message_fields(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
    extra: str,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    before = _message_count(seeded_messages_engine)
    body: dict[str, object] = {"body": "plain customer message", extra: "untrusted"}
    response = messages_client.post("/tickets/TKT-102/messages", json=body)
    assert response.status_code == 422
    assert _message_count(seeded_messages_engine) == before


@pytest.mark.parametrize(
    ("content", "content_type"),
    [
        ("body=encoded", "application/x-www-form-urlencoded"),
        ('{"body":"plain"}', "text/plain"),
    ],
)
def test_non_json_posts_are_rejected_without_writes(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
    content: str,
    content_type: str,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    before = _message_count(seeded_messages_engine)
    response = messages_client.post(
        "/tickets/TKT-102/messages",
        content=content,
        headers={"content-type": content_type},
    )
    assert response.status_code == 422
    assert _message_count(seeded_messages_engine) == before


def test_pagination_returns_total_and_validates_limit(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    for index in range(3):
        _add_seed_message(
            seeded_messages_engine,
            "TKT-102",
            f"page-{index}",
            FIXED_NOW - timedelta(minutes=3 - index),
        )
    response = messages_client.get("/tickets/TKT-102/messages?limit=2&offset=1")
    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert [item["body"] for item in response.json()["items"]] == ["page-1", "page-2"]
    assert messages_client.get("/tickets/TKT-102/messages?limit=501").status_code == 422


def test_failed_ticket_timestamp_update_rolls_back_the_new_message(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    before_count = _message_count(seeded_messages_engine)
    before_updated_at, before_status, _ = _ticket_values(seeded_messages_engine, "TKT-102")

    def fail_timestamp_update(*_args: object, **_kwargs: object) -> bool:
        raise RuntimeError("synthetic timestamp update failure")

    monkeypatch.setattr(
        message_repository,
        "advance_ticket_updated_at",
        fail_timestamp_update,
    )
    response = messages_client.post(
        "/tickets/TKT-102/messages", json={"body": "must roll back"}
    )
    assert response.status_code == 500
    assert _message_count(seeded_messages_engine) == before_count
    after_updated_at, after_status, _ = _ticket_values(seeded_messages_engine, "TKT-102")
    assert after_updated_at == before_updated_at
    assert after_status == before_status


def test_concurrent_posts_save_and_equal_timestamp_order_is_repeatable(
    seeded_messages_engine: Engine,
) -> None:
    with Session(seeded_messages_engine) as session:
        customer_id = session.scalar(
            select(Customer.id)
            .join(User, User.id == Customer.user_id)
            .where(User.email == CUSTOMER_A_EMAIL)
        )
    assert customer_id is not None

    from threading import Barrier

    start_together = Barrier(2)

    def post(body: str) -> str:
        with Session(seeded_messages_engine) as session:
            start_together.wait()
            message = message_service.post_customer_message(
                session,
                customer_id,
                "TKT-102",
                body,
                FIXED_CLOCK,
            )
            return str(message.id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        saved_ids = set(executor.map(post, ["concurrent-a", "concurrent-b"]))
    assert len(saved_ids) == 2

    with _client(seeded_messages_engine) as client:
        assert _login(client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
        first_read = client.get("/tickets/TKT-102/messages").json()["items"]
        second_read = client.get("/tickets/TKT-102/messages").json()["items"]
    first_tied_order = [
        item["id"]
        for item in first_read
        if item["body"].startswith("concurrent-")
    ]
    second_tied_order = [
        item["id"]
        for item in second_read
        if item["body"].startswith("concurrent-")
    ]
    assert set(first_tied_order) == saved_ids
    assert first_tied_order == second_tied_order


def test_internal_agent_and_system_messages_are_saved_but_have_no_endpoint(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
) -> None:
    with Session(seeded_messages_engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        assert ticket is not None
        ticket_id = ticket.id
        agent_message = message_service.add_internal_message(
            session,
            ticket_id,
            "agent",
            "Agent response",
            FIXED_CLOCK,
        )
        system_message = message_service.add_internal_message(
            session,
            ticket_id,
            "system",
            "System card",
            FIXED_CLOCK,
            card_type="status_card",
            card_payload={
                "ticket_status": "received",
                "status_text": "Received",
            },
        )
        assert agent_message.sender_role == "agent"
        assert system_message.sender_role == "system"

    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = messages_client.get("/tickets/TKT-102/messages")
    roles = {item["sender_role"] for item in response.json()["items"]}
    assert {"agent", "system"}.issubset(roles)
    app_paths = build_test_app().openapi()["paths"]
    assert set(app_paths["/tickets/{ticket_id}/messages"]) == {"get", "post"}
    assert not any("internal" in path for path in app_paths)


def test_message_response_only_contains_its_own_identifier_and_plain_text(
    messages_client: TestClient,
    seeded_messages_engine: Engine,
) -> None:
    _add_seed_message(seeded_messages_engine, "TKT-117", "other customer secret marker", FIXED_NOW)
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    posted = messages_client.post(
        "/tickets/TKT-102/messages", json={"body": "<b>literal plain text</b>"}
    )
    assert posted.status_code == 201
    response = messages_client.get("/tickets/TKT-102/messages")
    serialized = json.dumps(response.json())
    identifiers = set(UUID_PATTERN.findall(serialized))
    assert identifiers == {posted.json()["id"]}
    assert "other customer secret marker" not in serialized
    assert "password_hash" not in serialized
    assert "<b>literal plain text</b>" in serialized
    assert "ticket_id" not in response.json()["items"][-1]


def test_message_body_is_not_written_to_logs(
    messages_client: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert _login(messages_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    caplog.set_level(logging.INFO)
    marker = "synthetic-private-message-marker"
    response = messages_client.post(
        "/tickets/TKT-102/messages", json={"body": marker}
    )
    assert response.status_code == 201
    assert marker not in caplog.text
