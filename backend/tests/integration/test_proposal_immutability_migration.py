"""PostgreSQL checks for proposal-field immutability and its downgrade."""

from collections.abc import Generator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from alembic import command
from app.db.models.models import WorkflowRun
from scripts.seed_data import seed_data
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration
NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)


@pytest.fixture(scope="module")
def proposal_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    yield migration_control
    migration_control.downgrade()


def _insert_proposal(control: MigrationControl) -> None:
    with Session(control.engine) as session, session.begin():
        ticket = session.scalar(text("SELECT id FROM app.tickets WHERE display_id = 'TKT-102'"))
        assert ticket is not None
        run = WorkflowRun(
            ticket_id=ticket,
            thread_id=f"p3-1-trigger-{uuid4()}",
            status="running",
            started_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(run)
        session.flush()
        session.execute(
            text(
                """
                INSERT INTO app.action_proposals (
                    run_id, action_type, payload, payload_hash, status,
                    amount_minor, currency, created_at, updated_at
                ) VALUES (
                    :run_id, 'request_refund_approval', '{}'::jsonb, :payload_hash,
                    'pending', 100, 'INR', :now, :now
                )
                """
            ),
            {"run_id": run.id, "payload_hash": "a" * 64, "now": NOW},
        )


@pytest.mark.parametrize(
    ("column", "value"),
    [("action_type", "escalate"), ("amount_minor", 101), ("currency", "USD")],
)
def test_material_proposal_columns_are_immutable(
    proposal_database: MigrationControl,
    column: str,
    value: object,
) -> None:
    control = proposal_database
    _insert_proposal(control)
    with pytest.raises(DBAPIError):
        with control.engine.begin() as connection:
            connection.execute(
                text(
                    f"UPDATE app.action_proposals SET {column} = :value "
                    "WHERE payload_hash = :payload_hash"
                ),
                {"value": value, "payload_hash": "a" * 64},
            )


def test_downgrade_restores_old_guard_and_upgrade_reinstates_new_guard(
    proposal_database: MigrationControl,
) -> None:
    control = proposal_database
    _insert_proposal(control)
    command.downgrade(control.alembic_config, "20261115_01")
    with control.engine.begin() as connection:
        connection.execute(
            text("UPDATE app.action_proposals SET amount_minor = 101 WHERE payload_hash = :hash"),
            {"hash": "a" * 64},
        )

    command.upgrade(control.alembic_config, "head")
    with pytest.raises(DBAPIError):
        with control.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE app.action_proposals SET amount_minor = 102 "
                    "WHERE payload_hash = :hash"
                ),
                {"hash": "a" * 64},
            )
