"""Guarded checks for append-only audit history and its downgrade."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from alembic import command
from scripts.seed_data import seed_data
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration
PREVIOUS_REVISION = "20261121_02"
NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


def test_audit_append_only_trigger_rejects_mutation_and_downgrade_removes_it(
    migration_control: MigrationControl,
) -> None:
    migration_control.reset_and_upgrade()
    try:
        # I prove the trigger migration preserves audit rows already written at the prior revision.
        command.downgrade(migration_control.alembic_config, PREVIOUS_REVISION)
        with migration_control.engine.begin() as connection:
            seed_data(connection, NOW)
            ticket_id = connection.execute(
                text("SELECT id FROM app.tickets WHERE display_id = 'TKT-102'")
            ).scalar_one()
            run_id = uuid4()
            connection.execute(
                text(
                    "INSERT INTO app.workflow_runs "
                    "(id, ticket_id, thread_id, status, metrics, started_at, created_at, "
                    "updated_at) "
                    "VALUES (:id, :ticket_id, :thread_id, 'completed', '{}'::jsonb, "
                    ":created_at, :created_at, :created_at)"
                ),
                {"id": run_id, "ticket_id": ticket_id, "thread_id": str(run_id), "created_at": NOW},
            )
            event_id = uuid4()
            connection.execute(
                text(
                    "INSERT INTO app.audit_events "
                    "(id, run_id, ticket_id, actor, event_type, redacted_payload, created_at) "
                    "VALUES (:id, :run_id, :ticket_id, 'test', 'legacy_unknown_event', "
                    "'{\"legacy\":\"shape\"}'::jsonb, :created_at)"
                ),
                {
                    "id": event_id,
                    "run_id": run_id,
                    "ticket_id": ticket_id,
                    "created_at": NOW,
                },
            )

        command.upgrade(migration_control.alembic_config, "head")
        with migration_control.engine.begin() as connection:
            preserved = connection.execute(
                text(
                    "SELECT event_type, redacted_payload FROM app.audit_events WHERE id = :id"
                ),
                {"id": event_id},
            ).one()
        assert preserved.event_type == "legacy_unknown_event"
        assert preserved.redacted_payload == {"legacy": "shape"}

        with pytest.raises(DBAPIError):
            with migration_control.engine.begin() as connection:
                connection.execute(
                    text("UPDATE app.audit_events SET actor = 'changed' WHERE id = :id"),
                    {"id": event_id},
                )
        with pytest.raises(DBAPIError):
            with migration_control.engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM app.audit_events WHERE id = :id"), {"id": event_id}
                )

        command.downgrade(migration_control.alembic_config, PREVIOUS_REVISION)
        with migration_control.engine.begin() as connection:
            connection.execute(
                text("UPDATE app.audit_events SET actor = 'after-downgrade' WHERE id = :id"),
                {"id": event_id},
            )
            actor = connection.execute(
                text("SELECT actor FROM app.audit_events WHERE id = :id"), {"id": event_id}
            ).scalar_one()
        assert actor == "after-downgrade"
        command.upgrade(migration_control.alembic_config, "head")
    finally:
        migration_control.downgrade()
