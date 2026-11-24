"""Unit checks for evaluation database guards and per-case policy inputs."""

from __future__ import annotations

from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest
from pydantic import SecretStr
from sqlalchemy import Connection, Engine
from sqlalchemy.engine import make_url

from app.config import Settings
from app.db.base import Base
from evals.scenario_setup import (
    EVAL_INJECTION_SECTION,
    EVAL_INJECTION_TEXT,
    EvalDatabaseGuardError,
    app_tables_to_reset,
    assert_guarded_database,
    guarded_database_target,
    policy_documents_for_case,
    rebuild_guarded_app_schema,
)


def _settings(database_url: str, test_database_url: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(database_url),
        test_database_url=SecretStr(test_database_url),
        jwt_secret=SecretStr("synthetic-eval-setup-secret-" + "x" * 40),
        jwt_expiry_minutes=60,
        evidence_dir=Path("synthetic-eval-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


class _ScalarResult:
    def __init__(self, value: str) -> None:
        self.value = value

    def scalar_one(self) -> str:
        return self.value


class _CurrentDatabaseConnection:
    def __init__(self, database_name: str) -> None:
        self.database_name = database_name
        self.statements: list[str] = []

    def execute(self, statement: object) -> _ScalarResult:
        self.statements.append(str(statement))
        assert str(statement) == "SELECT current_database()"
        return _ScalarResult(self.database_name)


class _ConnectionContext:
    def __init__(self, connection: _CurrentDatabaseConnection) -> None:
        self.connection = connection

    def __enter__(self) -> _CurrentDatabaseConnection:
        return self.connection

    def __exit__(self, *_args: object) -> None:
        return None


def test_guard_rejects_development_database_name_even_when_url_differs() -> None:
    settings = _settings(
        "postgresql+psycopg://dev:fake@127.0.0.1:5432/csra_test",
        "postgresql+psycopg://test:fake@127.0.0.1:5432/csra_test",
    )

    with pytest.raises(EvalDatabaseGuardError, match="differ from the development database"):
        guarded_database_target(settings)


def test_live_current_database_must_match_guarded_test_name() -> None:
    settings = _settings(
        "postgresql+psycopg://dev:fake@127.0.0.1:5432/csra_dev",
        "postgresql+psycopg://test:fake@127.0.0.1:5432/csra_test",
    )

    with pytest.raises(EvalDatabaseGuardError, match="does not match"):
        assert_guarded_database(
            cast(Connection, _CurrentDatabaseConnection("csra_dev")), settings
        )


def test_schema_rebuild_refuses_development_engine_before_opening_connection() -> None:
    dev_url = "postgresql+psycopg://dev:fake@127.0.0.1:5432/csra_dev"
    test_url = "postgresql+psycopg://test:fake@127.0.0.1:5432/csra_test"
    settings = _settings(dev_url, test_url)
    engine = Mock()
    engine.url = make_url(dev_url)

    with pytest.raises(EvalDatabaseGuardError, match="not the guarded test database URL"):
        rebuild_guarded_app_schema(cast(Engine, engine), settings)

    engine.begin.assert_not_called()


def test_schema_rebuild_checks_live_database_before_dropping_app_schema() -> None:
    test_url = "postgresql+psycopg://test:fake@127.0.0.1:5432/csra_test"
    settings = _settings(
        "postgresql+psycopg://dev:fake@127.0.0.1:5432/csra_dev", test_url
    )
    live_connection = _CurrentDatabaseConnection("csra_dev")
    engine = Mock()
    engine.url = make_url(test_url)
    engine.begin.return_value = _ConnectionContext(live_connection)

    with pytest.raises(EvalDatabaseGuardError, match="does not match"):
        rebuild_guarded_app_schema(cast(Engine, engine), settings)

    assert live_connection.statements == ["SELECT current_database()"]


def test_reset_table_list_covers_all_registered_app_metadata() -> None:
    expected = {
        table.name
        for table in Base.metadata.tables.values()
        if table.schema == "app" and table.name != "alembic_version"
    }
    actual = {table.name for table in app_tables_to_reset()}

    assert actual == expected
    assert "alembic_version" not in actual
    assert {"policy_documents", "policy_chunks", "audit_events"} <= actual


def test_policy_corpus_is_selected_per_case_and_injection_is_synthetic() -> None:
    baseline = policy_documents_for_case("EV-OS-01")
    v2_case = policy_documents_for_case("EV-ER-07")
    injection_case = policy_documents_for_case("EV-AA-10")

    assert not any(
        item.document_key == "refund-eligibility" and item.version == "v2"
        for item in baseline
    )
    assert any(
        item.document_key == "refund-eligibility" and item.version == "v2"
        for item in v2_case
    )
    injected_sections = tuple(
        section
        for item in injection_case
        if item.document_key == "refund-eligibility" and item.version == "v1"
        for section in item.sections
        if section.reference == EVAL_INJECTION_SECTION
    )
    assert len(injected_sections) == 1
    assert injected_sections[0].content == EVAL_INJECTION_TEXT
    assert all(
        section.reference != EVAL_INJECTION_SECTION
        for item in baseline
        for section in item.sections
    )
