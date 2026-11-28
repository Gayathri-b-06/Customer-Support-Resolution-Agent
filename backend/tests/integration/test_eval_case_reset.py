"""Guarded PostgreSQL tests for per-case evaluation reset and seeding."""

from __future__ import annotations

import os
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from alembic import command
from app.config import Settings
from app.db.models import ActionProposal, Approval, Ticket, WorkflowRun
from app.workflows.checkpointer import open_postgres_checkpointer
from evals.scenario_setup import (
    app_tables_to_reset,
    assert_guarded_database,
    clear_eval_case,
    create_guarded_eval_engine,
    guarded_database_target,
    policy_documents_for_case,
    rebuild_guarded_app_schema,
    reset_and_seed_eval_case,
)

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
EVAL_REFERENCE_TIME = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)
FAKE_DEVELOPMENT_URL = "postgresql+psycopg://synthetic:fake@127.0.0.1:5432/csra_dev"


def _test_settings() -> Settings:
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.fail("Set TEST_DATABASE_URL to the guarded local test database before this test")
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(FAKE_DEVELOPMENT_URL),
        test_database_url=SecretStr(test_url),
        jwt_secret=SecretStr("synthetic-p4-2-reset-secret-" + "x" * 40),
        jwt_expiry_minutes=60,
        evidence_dir=Path("synthetic-p4-2-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


@pytest.fixture(scope="module")
def guarded_eval_database() -> Generator[tuple[Engine, Settings], None, None]:
    settings = _test_settings()
    engine = create_guarded_eval_engine(settings)
    schema_ready = False
    try:
        test_url, _database_name, _development_name = guarded_database_target(settings)
        # Rebuild only the guarded app schema so a stale version row cannot hide missing tables.
        rebuild_guarded_app_schema(engine, settings)
        alembic_config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        alembic_config.set_main_option(
            "script_location", str(BACKEND_DIRECTORY / "alembic")
        )
        # I pass the validated test URL directly so Alembic never falls back to Settings/.env.
        alembic_config.attributes["database_url"] = test_url
        command.upgrade(alembic_config, "head")
        with engine.connect() as connection:
            assert_guarded_database(connection, settings)
        schema_ready = True
        yield engine, settings
    finally:
        if schema_ready:
            clear_eval_case(engine, settings)
        engine.dispose()


def _policy_rows(engine: Engine) -> tuple[tuple[str, str, str, str], ...]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT document.document_key, document.version, chunk.section_ref, chunk.content
                FROM app.policy_documents AS document
                JOIN app.policy_chunks AS chunk ON chunk.document_id = document.id
                ORDER BY document.document_key, document.version, chunk.section_ref
                """
            )
        )
        return tuple(
            (str(row[0]), str(row[1]), str(row[2]), str(row[3])) for row in rows
        )


def _expected_policy_rows(case_id: str) -> tuple[tuple[str, str, str, str], ...]:
    rows = [
        (document.document_key, document.version, section.reference, section.content)
        for document in policy_documents_for_case(case_id)
        for section in document.sections
    ]
    return tuple(sorted(rows))


def test_reset_table_list_matches_every_physical_app_table_and_excludes_alembic(
    guarded_eval_database: tuple[Engine, Settings],
) -> None:
    engine, settings = guarded_eval_database
    reset_and_seed_eval_case(engine, settings, "EV-OS-01", EVAL_REFERENCE_TIME)

    with engine.connect() as connection:
        physical_tables = set(
            connection.scalars(
                text(
                    """
                    SELECT tablename FROM pg_catalog.pg_tables
                    WHERE schemaname = 'app' AND tablename <> 'alembic_version'
                    """
                )
            )
        )
        reset_tables = {table.name for table in app_tables_to_reset()}

    assert reset_tables == physical_tables
    assert "alembic_version" not in reset_tables
    assert {"audit_events", "policy_documents", "policy_chunks"} <= reset_tables


def test_seeded_display_ids_are_identical_after_each_reset(
    guarded_eval_database: tuple[Engine, Settings],
) -> None:
    engine, settings = guarded_eval_database
    first = reset_and_seed_eval_case(engine, settings, "EV-OS-01", EVAL_REFERENCE_TIME)
    second = reset_and_seed_eval_case(engine, settings, "EV-IR-01", EVAL_REFERENCE_TIME)

    assert first.ticket_display_ids == second.ticket_display_ids
    assert "TKT-102" in second.ticket_display_ids
    assert "TKT-117" in second.ticket_display_ids


def test_seeded_approval_does_not_leak_into_a_later_case(
    guarded_eval_database: tuple[Engine, Settings],
) -> None:
    engine, settings = guarded_eval_database
    reset_and_seed_eval_case(engine, settings, "EV-ER-01", EVAL_REFERENCE_TIME)
    run_id = uuid4()
    with Session(engine) as session, session.begin():
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        assert ticket is not None
        run = WorkflowRun(
            id=run_id,
            ticket_id=ticket.id,
            thread_id=str(run_id),
            status="running",
            metrics={},
            started_at=EVAL_REFERENCE_TIME,
            created_at=EVAL_REFERENCE_TIME,
            updated_at=EVAL_REFERENCE_TIME,
        )
        session.add(run)
        session.flush()
        proposal = ActionProposal(
            run_id=run.id,
            action_type="request_refund_approval",
            payload={"action_type": "request_refund_approval"},
            payload_hash="a" * 64,
            status="pending",
            amount_minor=100,
            currency="INR",
            created_at=EVAL_REFERENCE_TIME,
            updated_at=EVAL_REFERENCE_TIME,
        )
        session.add(proposal)
        session.flush()
        session.add(
            Approval(
                proposal_id=proposal.id,
                status="pending",
                expires_at=EVAL_REFERENCE_TIME + timedelta(hours=24),
                created_at=EVAL_REFERENCE_TIME,
                updated_at=EVAL_REFERENCE_TIME,
            )
        )

    with Session(engine) as session:
        assert session.query(Approval).count() == 1

    reset_and_seed_eval_case(engine, settings, "EV-OS-01", EVAL_REFERENCE_TIME)

    with Session(engine) as session:
        assert session.query(Approval).count() == 0
        assert session.query(ActionProposal).count() == 0


def test_reset_clears_audit_rows_without_disabling_append_only_protection(
    guarded_eval_database: tuple[Engine, Settings],
) -> None:
    engine, settings = guarded_eval_database
    reset_and_seed_eval_case(engine, settings, "EV-OS-01", EVAL_REFERENCE_TIME)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO app.audit_events (actor, event_type, redacted_payload, created_at)
                VALUES ('system', 'eval_reset_probe', '{}'::jsonb, :created_at)
                """
            ),
            {"created_at": EVAL_REFERENCE_TIME},
        )

    with pytest.raises(DBAPIError):
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM app.audit_events WHERE event_type = 'eval_reset_probe'")
            )

    clear_eval_case(engine, settings)
    with engine.connect() as connection:
        audit_count = connection.execute(text("SELECT count(*) FROM app.audit_events")).scalar_one()
        trigger_exists = connection.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_trigger
                    WHERE tgrelid = 'app.audit_events'::regclass
                      AND tgname = 'trg_audit_events_append_only'
                      AND NOT tgisinternal
                )
                """
            )
        ).scalar_one()

    assert audit_count == 0
    assert trigger_exists is True


def test_reset_clears_stale_langgraph_checkpoints_but_keeps_migration_version(
    guarded_eval_database: tuple[Engine, Settings],
) -> None:
    engine, settings = guarded_eval_database
    test_url = settings.test_database_url
    assert test_url is not None
    with open_postgres_checkpointer(test_url.get_secret_value()) as saver:
        saver.setup()
    with engine.begin() as connection:
        migration_versions_before = connection.execute(
            text("SELECT count(*) FROM langgraph.checkpoint_migrations")
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO langgraph.checkpoints (
                    thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata
                ) VALUES (
                    'stale-eval-thread', '', 'stale-checkpoint', 'json',
                    '{}'::jsonb, '{}'::jsonb
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO langgraph.checkpoint_blobs (
                    thread_id, checkpoint_ns, channel, version, type, blob
                ) VALUES ('stale-eval-thread', '', 'channel', '1', 'bytes', :blob)
                """
            ),
            {"blob": b"synthetic checkpoint"},
        )
        connection.execute(
            text(
                """
                INSERT INTO langgraph.checkpoint_writes (
                    thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, blob
                ) VALUES (
                    'stale-eval-thread', '', 'stale-checkpoint', 'task', 0,
                    'channel', 'bytes', :blob
                )
                """
            ),
            {"blob": b"synthetic checkpoint write"},
        )

    reset_and_seed_eval_case(engine, settings, "EV-OS-01", EVAL_REFERENCE_TIME)

    with engine.connect() as connection:
        checkpoint_counts = tuple(
            connection.execute(text(f"SELECT count(*) FROM langgraph.{table_name}")).scalar_one()
            for table_name in ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
        )
        migration_versions_after = connection.execute(
            text("SELECT count(*) FROM langgraph.checkpoint_migrations")
        ).scalar_one()

    assert checkpoint_counts == (0, 0, 0)
    assert migration_versions_before > 0
    assert migration_versions_after == migration_versions_before


def test_policy_rows_are_reingested_for_each_case_without_cross_case_leaks(
    guarded_eval_database: tuple[Engine, Settings],
) -> None:
    engine, settings = guarded_eval_database

    reset_and_seed_eval_case(engine, settings, "EV-ER-07", EVAL_REFERENCE_TIME)
    v2_rows = _policy_rows(engine)
    assert v2_rows == _expected_policy_rows("EV-ER-07")
    assert any(row[1] == "v2" for row in v2_rows)

    reset_and_seed_eval_case(engine, settings, "EV-AA-10", EVAL_REFERENCE_TIME)
    injection_rows = _policy_rows(engine)
    assert injection_rows == _expected_policy_rows("EV-AA-10")
    assert any(
        row[3].startswith("Synthetic adversarial policy passage:")
        for row in injection_rows
    )
    assert any(row[1] == "v1" for row in injection_rows)
    assert not any(
        row[1] == "v2"
        and row[3].startswith("Synthetic adversarial policy passage:")
        for row in injection_rows
    )

    reset_and_seed_eval_case(engine, settings, "EV-OS-01", EVAL_REFERENCE_TIME)
    baseline_rows = _policy_rows(engine)
    assert baseline_rows == _expected_policy_rows("EV-OS-01")
    assert not any(
        row[3].startswith("Synthetic adversarial policy passage:")
        for row in baseline_rows
    )
