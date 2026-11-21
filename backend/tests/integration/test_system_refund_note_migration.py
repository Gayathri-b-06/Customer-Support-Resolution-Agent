"""Guarded PostgreSQL checks for the system-written refund note kind."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from alembic import command
from scripts.seed_data import seed_data
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration
PREVIOUS_REVISION = "20261121_01"
NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)


def test_system_refund_note_migration_downgrade_maps_to_legacy_kind(
    migration_control: MigrationControl,
) -> None:
    migration_control.reset_and_upgrade()
    try:
        with migration_control.engine.begin() as connection:
            seed_data(connection, NOW)
            ticket_id = connection.execute(
                text("SELECT id FROM app.tickets WHERE display_id = 'TKT-102'")
            ).scalar_one()
            reviewer_id = connection.execute(
                text("SELECT id FROM app.users WHERE role = 'reviewer' LIMIT 1")
            ).scalar_one()
            note_id = uuid4()
            connection.execute(
                text(
                    "INSERT INTO app.ticket_notes "
                    "(id, ticket_id, author_id, kind, body, created_at) "
                    "VALUES (:id, :ticket_id, :author_id, 'system_refund_confirmed', "
                    "'Synthetic system note', :created_at)"
                ),
                {
                    "id": note_id,
                    "ticket_id": ticket_id,
                    "author_id": reviewer_id,
                    "created_at": NOW,
                },
            )

        command.downgrade(migration_control.alembic_config, PREVIOUS_REVISION)
        with migration_control.engine.connect() as connection:
            downgraded_kind = connection.execute(
                text("SELECT kind FROM app.ticket_notes WHERE id = :id"), {"id": note_id}
            ).scalar_one()
            constraint = connection.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'ck_ticket_notes_kind'"
                )
            ).scalar_one()
        assert downgraded_kind == "note"
        assert "system_refund_confirmed" not in constraint

        command.upgrade(migration_control.alembic_config, "head")
        with migration_control.engine.connect() as connection:
            upgraded_constraint = connection.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'ck_ticket_notes_kind'"
                )
            ).scalar_one()
        assert "system_refund_confirmed" in upgraded_constraint
    finally:
        migration_control.downgrade()
