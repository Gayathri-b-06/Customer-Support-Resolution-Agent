"""Guarded API tests for owner-scoped redacted audit timelines."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db_session
from app.config import Settings
from app.services import audit_service
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)
TEST_SECRET = "P3-7-synthetic-audit-test-secret-" + "a" * 48
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@127.0.0.1:5432/audit_test"


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(UNUSED_DATABASE_URL),
        test_database_url=SecretStr(UNUSED_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-audit-test-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


@pytest.fixture
def audit_api_context(
    migration_control: MigrationControl,
) -> Generator[tuple[MigrationControl, UUID, UUID], None, None]:
    migration_control.reset_and_upgrade()
    try:
        with migration_control.engine.begin() as connection:
            seed_data(connection, NOW)
            run_id = uuid4()
            ticket_id = connection.execute(
                text("SELECT id FROM app.tickets WHERE display_id = 'TKT-102'")
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO app.workflow_runs "
                    "(id, ticket_id, thread_id, status, metrics, started_at, created_at, "
                    "updated_at) VALUES (:id, :ticket_id, :thread_id, 'completed', "
                    "'{}'::jsonb, :now, :now, :now)"
                ),
                {"id": run_id, "ticket_id": ticket_id, "thread_id": str(run_id), "now": NOW},
            )
            event_ids = (uuid4(), uuid4(), uuid4())
            for event_id, event_type, payload in (
                (event_ids[0], "classification_completed", '{"category":"refund_request"}'),
                (event_ids[1], "legacy_unrecognized_event", '{"legacy_private_text":"synthetic"}'),
                (event_ids[2], "tool_completed", '{"tool":"get_order","success":true}'),
            ):
                connection.execute(
                    text(
                        "INSERT INTO app.audit_events "
                        "(id, run_id, ticket_id, actor, event_type, redacted_payload, created_at) "
                        "VALUES (:id, :run_id, :ticket_id, 'workflow', :event_type, "
                        "CAST(:payload AS jsonb), :created_at)"
                    ),
                    {
                        "id": event_id,
                        "run_id": run_id,
                        "ticket_id": ticket_id,
                        "event_type": event_type,
                        "payload": payload,
                        "created_at": NOW,
                    },
                )
        yield migration_control, run_id, ticket_id
    finally:
        migration_control.downgrade()


def _client(engine: object) -> TestClient:
    app = build_test_app()

    def override_session() -> Iterator[Session]:
        with Session(engine) as session:  # type: ignore[arg-type]
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = _settings
    return TestClient(app, raise_server_exceptions=False)


def test_owner_gets_stable_paginated_timeline_and_unknown_legacy_label(
    audit_api_context: tuple[MigrationControl, UUID, UUID],
) -> None:
    control, run_id, _ticket_id = audit_api_context
    with _client(control.engine) as client:
        assert client.post(
            "/auth/login",
            json={
                "email": "ananya.customer@example.test",
                "password": "FakeCustomerOne!2026",
            },
        ).status_code == 200
        first = client.get(f"/runs/{run_id}/events?limit=2")
        second = client.get(f"/runs/{run_id}/events?limit=2&offset=2")
        over_limit = client.get(f"/runs/{run_id}/events?limit=501")
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["total"] == 3
    assert len(first.json()["items"]) == 2
    assert len(second.json()["items"]) == 1
    assert first.json()["limit"] == 2 and first.json()["offset"] == 0
    assert over_limit.status_code == 422
    legacy = next(
        item for item in first.json()["items"] + second.json()["items"]
        if item["label"] == "Activity recorded"
    )
    assert legacy["payload"] == {}
    assert "legacy_private_text" not in str(first.content + second.content)


def test_audit_writer_drops_customer_text_prompt_tool_result_and_unknown_fields(
    audit_api_context: tuple[MigrationControl, UUID, UUID],
) -> None:
    control, run_id, _ticket_id = audit_api_context
    customer_text = "Synthetic customer text must not be stored."
    prompt_text = "Synthetic prompt must not be stored."
    tool_result = {"order_id": "ORD-SYNTHETIC-SECRET"}
    with Session(control.engine) as session:
        with session.begin():
            event = audit_service.add_event(
                session,
                run_id=run_id,
                event_type="classification_completed",
                actor="workflow",
                payload={
                    "category": "refund_request",
                    "customer_text": customer_text,
                    "prompt": prompt_text,
                    "tool_result": tool_result,
                    "unrecognized_field": "Synthetic unknown field.",
                },
                created_at=NOW,
            )
            event_id = event.id

    with control.engine.connect() as connection:
        raw_payload = connection.execute(
            text("SELECT redacted_payload FROM app.audit_events WHERE id = :event_id"),
            {"event_id": event_id},
        ).scalar_one()
    assert raw_payload == {"category": "refund_request"}
    raw_text = str(raw_payload)
    assert customer_text not in raw_text
    assert prompt_text not in raw_text
    assert "ORD-SYNTHETIC-SECRET" not in raw_text
    assert "unrecognized_field" not in raw_text


def test_foreign_and_missing_run_events_have_identical_not_found_response(
    audit_api_context: tuple[MigrationControl, UUID, UUID],
) -> None:
    control, run_id, _ticket_id = audit_api_context
    with _client(control.engine) as client:
        assert client.post(
            "/auth/login",
            json={
                "email": "bharat.customer@example.test",
                "password": "FakeCustomerTwo!2026",
            },
        ).status_code == 200
        foreign = client.get(f"/runs/{run_id}/events")
        missing = client.get(f"/runs/{uuid4()}/events")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content


def test_reviewer_gets_404_for_run_outside_current_queue(
    audit_api_context: tuple[MigrationControl, UUID, UUID],
) -> None:
    control, run_id, _ticket_id = audit_api_context
    with _client(control.engine) as client:
        assert client.post(
            "/auth/login",
            json={
                "email": "reena.reviewer@example.test",
                "password": "FakeReviewer!2026",
            },
        ).status_code == 200
        response = client.get(f"/runs/{run_id}/events")
    assert response.status_code == 404


def test_reviewer_reads_events_only_when_ticket_is_queue_visible(
    audit_api_context: tuple[MigrationControl, UUID, UUID],
) -> None:
    control, run_id, ticket_id = audit_api_context
    with control.engine.begin() as connection:
        connection.execute(
            text("UPDATE app.tickets SET status = 'escalated' WHERE id = :ticket_id"),
            {"ticket_id": ticket_id},
        )
    with _client(control.engine) as client:
        assert client.post(
            "/auth/login",
            json={
                "email": "reena.reviewer@example.test",
                "password": "FakeReviewer!2026",
            },
        ).status_code == 200
        response = client.get(f"/runs/{run_id}/events")
    assert response.status_code == 200
    assert response.json()["total"] == 3
