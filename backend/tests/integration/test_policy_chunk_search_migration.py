"""PostgreSQL coverage for the Phase 2 policy retrieval schema migration."""

from __future__ import annotations

from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "20261024_01"


def _insert_policy_chunk(engine: Engine, content: str) -> UUID:
    with engine.begin() as connection:
        document_id = connection.execute(
            text(
                """
                INSERT INTO app.policy_documents (
                    document_key, version, category, effective_from, rule_params
                )
                VALUES (:document_key, 'test-v1', 'refund_request', CURRENT_TIMESTAMP, '{}')
                RETURNING id
                """
            ),
            {"document_key": f"migration-test-{uuid4().hex}"},
        ).scalar_one()
        chunk_id = connection.execute(
            text(
                """
                INSERT INTO app.policy_chunks (document_id, section_ref, content)
                VALUES (:document_id, 'test-section', :content)
                RETURNING id
                """
            ),
            {"document_id": document_id, "content": content},
        ).scalar_one()
        return cast(UUID, chunk_id)


def test_policy_chunk_stores_2048_vector_and_rejects_wrong_dimensions(
    migrated_engine: Engine,
) -> None:
    chunk_id = _insert_policy_chunk(migrated_engine, "Synthetic vector test passage")
    expected = [index / 2048 for index in range(2048)]
    vector_literal = "[" + ",".join(f"{value:.12f}" for value in expected) + "]"

    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE app.policy_chunks "
                "SET embedding = CAST(:embedding AS vector) WHERE id = :id"
            ),
            {"embedding": vector_literal, "id": chunk_id},
        )
        actual_text = connection.execute(
            text("SELECT embedding::text FROM app.policy_chunks WHERE id = :id"),
            {"id": chunk_id},
        ).scalar_one()

    actual = [float(value) for value in actual_text.strip("[]").split(",")]
    assert len(actual) == 2048
    assert actual == pytest.approx(expected, abs=1e-7)

    with migrated_engine.connect() as connection:
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE app.policy_chunks "
                        "SET embedding = CAST(:embedding AS vector(2048)) WHERE id = :id"
                    ),
                    {"embedding": "[0.1,0.2,0.3]", "id": chunk_id},
                )


def test_upgrade_backfills_search_vector_for_existing_policy_chunks(
    migration_control: MigrationControl,
) -> None:
    migration_control.reset_and_upgrade()
    try:
        command.downgrade(migration_control.alembic_config, PREVIOUS_REVISION)
        chunk_id = _insert_policy_chunk(
            migration_control.engine,
            "Synthetic legacy passage contains jubilantrefundtoken for search.",
        )

        command.upgrade(migration_control.alembic_config, "head")

        with migration_control.engine.connect() as connection:
            search_vector = connection.execute(
                text("SELECT search_vector::text FROM app.policy_chunks WHERE id = :id"),
                {"id": chunk_id},
            ).scalar_one()

        assert "jubilantrefundtoken" in search_vector
    finally:
        migration_control.downgrade()
