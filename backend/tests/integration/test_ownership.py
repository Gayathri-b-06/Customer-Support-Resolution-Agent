"""Guarded PostgreSQL tests for shared customer ownership checks."""

from __future__ import annotations

import logging
from collections.abc import Generator, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast
from urllib.parse import quote
from uuid import UUID

import pytest
from fastapi import APIRouter, Body, Depends, Query
from fastapi.testclient import TestClient
from httpx import Response as HttpxResponse
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db_session, get_signed_in_customer_id
from app.config import Settings
from app.db.models.models import Customer, Message, Order, Ticket, TicketEvidence, User
from app.domain.enums import EligibilityOutcome, ReasonCode, Role
from app.services import ownership
from app.services.auth_service import hash_password
from app.services.eligibility import EligibilityResult
from app.services.eligibility_loader import load_eligibility_input
from scripts.seed_data import seed_data
from tests.app_support import build_test_app

pytestmark = pytest.mark.integration

FIXED_REFERENCE = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
TEST_SECRET = "P1-9-synthetic-test-secret-" + "q" * 48
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@localhost:5432/ownership_test"
CUSTOMER_A_EMAIL = "ananya.customer@example.test"
CUSTOMER_A_PASSWORD = "FakeCustomerOne!2026"
CUSTOMER_B_EMAIL = "bharat.customer@example.test"
CUSTOMER_B_PASSWORD = "FakeCustomerTwo!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"


@pytest.fixture
def seeded_ownership_engine(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_REFERENCE)
    with Session(migrated_engine) as session:
        for ticket_display_id, suffix in (("TKT-102", "a"), ("TKT-117", "b")):
            ticket = session.scalar(
                select(Ticket).where(Ticket.display_id == ticket_display_id)
            )
            assert ticket is not None
            session.add(
                TicketEvidence(
                    ticket_id=ticket.id,
                    kind="photo",
                    storage_key=f"synthetic-ownership-{suffix}",
                    original_name=f"synthetic-{suffix}.png",
                    content_type="image/png",
                    size_bytes=10,
                    sha256=(suffix * 64)[:64],
                )
            )
            session.add(
                Message(
                    ticket_id=ticket.id,
                    sender_role="customer",
                    body=f"synthetic message {suffix}",
                )
            )
        session.commit()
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


def _test_router() -> APIRouter:
    router = APIRouter(prefix="/_test/ownership")

    @router.get("/orders/{display_id}")
    def order_for_customer(
        display_id: str,
        session: Session = Depends(get_db_session),
        signed_customer_id: UUID = Depends(get_signed_in_customer_id),
        _untrusted_customer_id: str | None = Query(default=None, alias="customer_id"),
    ) -> dict[str, str]:
        order = ownership.order_for_customer(session, signed_customer_id, display_id)
        return {"display_id": order.display_id}

    @router.get("/tickets/{display_id}")
    def ticket_for_customer(
        display_id: str,
        session: Session = Depends(get_db_session),
        signed_customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> dict[str, str]:
        ticket = ownership.ticket_for_customer(session, signed_customer_id, display_id)
        return {"display_id": ticket.display_id}

    @router.get("/tickets/{ticket_display_id}/evidence/{evidence_id}")
    def evidence_for_customer(
        ticket_display_id: str,
        evidence_id: str,
        session: Session = Depends(get_db_session),
        signed_customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> dict[str, str]:
        evidence = ownership.evidence_for_customer_ticket(
            session, signed_customer_id, ticket_display_id, evidence_id
        )
        return {"id": str(evidence.id)}

    @router.post("/tickets/{ticket_display_id}/messages")
    def messages_for_customer(
        ticket_display_id: str,
        _body: dict[str, object] = Body(...),
        session: Session = Depends(get_db_session),
        signed_customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> dict[str, list[str]]:
        messages = ownership.messages_for_customer_ticket(
            session, signed_customer_id, ticket_display_id
        )
        return {"messages": [message.body for message in messages]}

    @router.get("/profile")
    def customer_profile(customer_id: UUID = Depends(get_signed_in_customer_id)) -> dict[str, str]:
        return {"customer_id": str(customer_id)}

    @router.get("/ticket-orders/{ticket_display_id}")
    def order_for_ticket(
        ticket_display_id: str,
        session: Session = Depends(get_db_session),
        signed_customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> dict[str, str]:
        ownership.ticket_for_customer(session, signed_customer_id, ticket_display_id)
        order = ownership.order_for_customer_ticket(
            session, signed_customer_id, ticket_display_id
        )
        return {"display_id": order.display_id}

    return router


def _client(engine: Engine) -> TestClient:
    app = build_test_app()
    app.include_router(_test_router())

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = _test_settings
    return TestClient(app)


@pytest.fixture
def ownership_client(seeded_ownership_engine: Engine) -> Generator[TestClient, None, None]:
    with _client(seeded_ownership_engine) as client:
        yield client


def _login(client: TestClient, email: str, password: str) -> HttpxResponse:
    return cast(
        HttpxResponse,
        client.post("/auth/login", json={"email": email, "password": password}),
    )


def _evidence_id(engine: Engine, ticket_display_id: str) -> str:
    with Session(engine) as session:
        evidence_id = session.scalar(
            select(TicketEvidence.id)
            .join(Ticket, Ticket.id == TicketEvidence.ticket_id)
            .where(Ticket.display_id == ticket_display_id)
        )
    assert evidence_id is not None
    return str(evidence_id)


class _ResponseLike(Protocol):
    @property
    def status_code(self) -> int: ...

    @property
    def content(self) -> bytes: ...

    @property
    def headers(self) -> object: ...


def _not_found_signature(response: _ResponseLike) -> tuple[int, bytes, dict[str, str]]:
    headers = cast(Mapping[str, str], response.headers)
    return response.status_code, response.content, dict(headers)


def _request(client: TestClient, method: str, path: str) -> HttpxResponse:
    if method == "post":
        return cast(
            HttpxResponse,
            client.post(path, json={"customer_id": "ignored"}),
        )
    return cast(HttpxResponse, client.get(path))


def test_owner_can_read_order_ticket_messages_and_evidence(
    ownership_client: TestClient, seeded_ownership_engine: Engine
) -> None:
    assert _login(ownership_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    evidence_id = _evidence_id(seeded_ownership_engine, "TKT-102")

    order = ownership_client.get("/_test/ownership/orders/ORD102")
    ticket = ownership_client.get("/_test/ownership/tickets/TKT-102")
    messages = ownership_client.post(
        "/_test/ownership/tickets/TKT-102/messages", json={"customer_id": "ignored"}
    )
    evidence = ownership_client.get(
        f"/_test/ownership/tickets/TKT-102/evidence/{evidence_id}"
    )

    assert order.status_code == 200 and order.json() == {"display_id": "ORD102"}
    assert ticket.status_code == 200 and ticket.json() == {"display_id": "TKT-102"}
    assert messages.status_code == 200 and messages.json() == {"messages": ["synthetic message a"]}
    assert evidence.status_code == 200 and evidence.json() == {"id": evidence_id}


def test_other_customer_gets_same_not_found_for_orders_tickets_messages_and_evidence(
    ownership_client: TestClient, seeded_ownership_engine: Engine
) -> None:
    assert _login(ownership_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    evidence_id = _evidence_id(seeded_ownership_engine, "TKT-102")

    responses = [
        ownership_client.get("/_test/ownership/orders/ORD102"),
        ownership_client.get("/_test/ownership/tickets/TKT-102"),
        ownership_client.post(
            "/_test/ownership/tickets/TKT-102/messages", json={"customer_id": "ignored"}
        ),
        ownership_client.get(
            f"/_test/ownership/tickets/TKT-102/evidence/{evidence_id}"
        ),
    ]

    assert all(response.status_code == 404 for response in responses)
    assert all(response.json() == {
        "error": {"code": "not_found", "message": "We couldn't find that."}
    } for response in responses)


@pytest.mark.parametrize(
    ("path", "method"),
    [
        ("/_test/ownership/orders/ORD999", "get"),
        ("/_test/ownership/tickets/TKT-999", "get"),
        ("/_test/ownership/tickets/TKT-999/messages", "post"),
    ],
)
def test_missing_and_not_owned_records_have_byte_identical_not_found_responses(
    ownership_client: TestClient, path: str, method: str
) -> None:
    assert _login(ownership_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    missing = _request(ownership_client, method, path)
    not_owned_path = path.replace("ORD999", "ORD117").replace("TKT-999", "TKT-117")
    not_owned = _request(ownership_client, method, not_owned_path)

    assert _not_found_signature(missing) == _not_found_signature(not_owned)


@pytest.mark.parametrize(
    "display_id",
    ["TKT-102 ", "tkt-102", "TKT%102", "X" * 4096],
)
def test_display_ids_are_exact_and_odd_values_return_same_not_found(
    ownership_client: TestClient, display_id: str
) -> None:
    assert _login(ownership_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    path = "/_test/ownership/tickets/" + quote(display_id, safe="")
    response = ownership_client.get(path)
    missing = ownership_client.get("/_test/ownership/tickets/TKT-999")

    assert _not_found_signature(response) == _not_found_signature(missing)


@pytest.mark.parametrize("evidence_id", ["not-a-uuid", " ", "%", "x" * 4096])
def test_malformed_or_extremely_long_evidence_ids_return_not_found(
    ownership_client: TestClient, evidence_id: str
) -> None:
    assert _login(ownership_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    path = f"/_test/ownership/tickets/TKT-102/evidence/{quote(evidence_id, safe='')}"
    response = ownership_client.get(path)
    missing = ownership_client.get(
        "/_test/ownership/tickets/TKT-102/evidence/00000000-0000-0000-0000-000000000001"
    )

    assert _not_found_signature(response) == _not_found_signature(missing)


def test_evidence_requires_the_matching_owned_ticket_and_evidence_pair(
    ownership_client: TestClient, seeded_ownership_engine: Engine
) -> None:
    assert _login(ownership_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    evidence_a = _evidence_id(seeded_ownership_engine, "TKT-102")
    evidence_b = _evidence_id(seeded_ownership_engine, "TKT-117")

    correct = ownership_client.get(
        f"/_test/ownership/tickets/TKT-102/evidence/{evidence_a}"
    )
    own_ticket_other_evidence = ownership_client.get(
        f"/_test/ownership/tickets/TKT-102/evidence/{evidence_b}"
    )
    other_ticket_evidence = ownership_client.get(
        f"/_test/ownership/tickets/TKT-117/evidence/{evidence_b}"
    )
    missing_evidence = ownership_client.get(
        "/_test/ownership/tickets/TKT-102/evidence/00000000-0000-0000-0000-000000000001"
    )

    assert correct.status_code == 200
    assert own_ticket_other_evidence.status_code == 404
    assert other_ticket_evidence.status_code == 404
    assert _not_found_signature(missing_evidence) == _not_found_signature(other_ticket_evidence)


def test_ticket_with_another_customers_order_is_denied_by_loader(
    ownership_client: TestClient, seeded_ownership_engine: Engine
) -> None:
    assert _login(ownership_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    with Session(seeded_ownership_engine) as session:
        other_order_id = session.scalar(select(Order.id).where(Order.display_id == "ORD117"))
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        assert other_order_id is not None and ticket is not None
        ticket.order_id = other_order_id
        session.commit()

        with pytest.raises(ownership.NotFoundError):
            ownership.order_for_customer_ticket(session, ticket.customer_id, "TKT-102")
        loaded = load_eligibility_input(session, "TKT-102", ticket.customer_id)

    assert isinstance(loaded, EligibilityResult)
    assert loaded.outcome is EligibilityOutcome.ESCALATE
    assert loaded.reason is ReasonCode.ORDER_NOT_VERIFIED


def test_signed_in_customer_profile_is_reloaded_and_missing_row_gives_403(
    ownership_client: TestClient, seeded_ownership_engine: Engine
) -> None:
    password = "SyntheticOrphanCustomer!2026"
    with Session(seeded_ownership_engine) as session:
        user = User(
            email="orphan.customer@example.test",
            password_hash=hash_password(password),
            role=Role.CUSTOMER.value,
            display_name="Synthetic Orphan",
        )
        session.add(user)
        session.flush()
        profile = Customer(user_id=user.id, name=user.display_name)
        session.add(profile)
        session.commit()
        user_id = user.id
        customer_id = profile.id

    login = _login(ownership_client, "orphan.customer@example.test", password)
    assert login.status_code == 200
    before = ownership_client.get("/_test/ownership/profile")
    assert before.status_code == 200 and before.json()["customer_id"] == str(customer_id)

    # I delete a synthetic profile with no order or ticket rows referencing it.
    with Session(seeded_ownership_engine) as session:
        profile_row = session.scalar(select(Customer).where(Customer.user_id == user_id))
        assert profile_row is not None
        session.delete(profile_row)
        session.commit()

    after = ownership_client.get("/_test/ownership/profile")
    assert after.status_code == 403
    assert after.json()["error"]["code"] == "FORBIDDEN"


def test_customer_id_in_query_or_body_cannot_override_signed_in_customer(
    ownership_client: TestClient, seeded_ownership_engine: Engine
) -> None:
    assert _login(ownership_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    with Session(seeded_ownership_engine) as session:
        customer_a_id = session.scalar(
            select(Customer.id).join(User, User.id == Customer.user_id).where(
                User.email == CUSTOMER_A_EMAIL
            )
        )
    assert customer_a_id is not None

    query_override = ownership_client.get(
        f"/_test/ownership/orders/ORD102?customer_id={customer_a_id}"
    )
    body_override = ownership_client.post(
        "/_test/ownership/tickets/TKT-102/messages",
        json={"customer_id": str(customer_a_id)},
    )

    assert query_override.status_code == 404
    assert body_override.status_code == 404


def test_reviewer_gets_403_on_test_only_customer_route(ownership_client: TestClient) -> None:
    assert _login(ownership_client, REVIEWER_EMAIL, REVIEWER_PASSWORD).status_code == 200
    response = ownership_client.get("/_test/ownership/profile")
    assert response.status_code == 403


def test_real_app_does_not_register_test_only_ownership_routes() -> None:
    route_paths = {getattr(route, "path", "") for route in build_test_app().routes}
    assert not any(path.startswith("/_test/ownership") for path in route_paths)


def test_denied_lookup_logs_do_not_reveal_other_customers_records(
    ownership_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    assert _login(ownership_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    caplog.set_level(logging.INFO)
    ownership_client.get("/_test/ownership/orders/ORD102")
    ownership_client.get("/_test/ownership/tickets/TKT-102")

    assert "ORD102" not in caplog.text
    assert "TKT-102" not in caplog.text
    assert "Ananya" not in caplog.text
