"""Guarded migration checks for reconciliation age metadata."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import inspect, text

from alembic import command
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration


BASE_RULE_PARAMS = {
    "return_window_days": 7,
    "damage_report_window_hours": 48,
    "approval_expiry_hours": 24,
    "evidence_max_bytes": 5242880,
    "evidence_allowed_types": ["image/jpeg", "image/png"],
    "store_timezone": "Asia/Kolkata",
    "currency": "INR",
}


def test_migration_adds_reconciliation_fields_and_backfills_existing_policy(
    migration_control: MigrationControl,
) -> None:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO app.policy_documents "
                "(document_key, version, category, effective_from, source_uri, rule_params) "
                "VALUES ('reconciliation-test', 'v1', 'refund_request', :effective_from, "
                "'synthetic-test', CAST(:rule_params AS jsonb))"
            ),
            {
                "effective_from": datetime(2025, 1, 1, tzinfo=UTC),
                "rule_params": json.dumps(BASE_RULE_PARAMS),
            },
        )
    command.downgrade(migration_control.alembic_config, "20261120_01")
    command.upgrade(migration_control.alembic_config, "head")

    with migration_control.engine.connect() as connection:
        columns = {
            column["name"]
            for column in inspect(connection).get_columns("refund_operations", schema="app")
        }
        policy_params = connection.execute(
            text(
                "SELECT rule_params FROM app.policy_documents "
                "WHERE document_key = 'reconciliation-test'"
            )
        ).scalar_one()

    assert "reconciliation_started_at" in columns
    assert "reconciliation_escalated_at" in columns
    assert policy_params["reconciliation_max_age_hours"] == 24

    command.downgrade(migration_control.alembic_config, "20261120_01")
    with migration_control.engine.connect() as connection:
        downgraded_columns = {
            column["name"]
            for column in inspect(connection).get_columns("refund_operations", schema="app")
        }
        downgraded_params = connection.execute(
            text(
                "SELECT rule_params FROM app.policy_documents "
                "WHERE document_key = 'reconciliation-test'"
            )
        ).scalar_one()
    assert "reconciliation_started_at" not in downgraded_columns
    assert "reconciliation_escalated_at" not in downgraded_columns
    assert "reconciliation_max_age_hours" not in downgraded_params
    migration_control.downgrade()
