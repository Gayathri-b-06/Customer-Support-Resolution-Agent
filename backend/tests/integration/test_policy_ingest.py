"""Guarded PostgreSQL tests for policy ingestion without Phase 2 embeddings."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from app.policies.policy_documents import document_paths, parse_policy_file
from scripts.ingest_policies import ingest_policies, load_policy_documents

pytestmark = pytest.mark.integration

DOCUMENTS_DIRECTORY = Path(__file__).resolve().parents[2] / "app" / "policies" / "documents"


def _ingest(engine: Engine) -> None:
    with engine.begin() as connection:
        ingest_policies(connection)


def test_policy_ingest_is_repeatable_and_matches_source_files(migrated_engine: Engine) -> None:
    expected_documents = load_policy_documents()
    _ingest(migrated_engine)
    with migrated_engine.connect() as connection:
        first_counts = (
            connection.execute(text("SELECT count(*) FROM app.policy_documents")).scalar_one(),
            connection.execute(text("SELECT count(*) FROM app.policy_chunks")).scalar_one(),
        )
    _ingest(migrated_engine)
    with migrated_engine.connect() as connection:
        second_counts = (
            connection.execute(text("SELECT count(*) FROM app.policy_documents")).scalar_one(),
            connection.execute(text("SELECT count(*) FROM app.policy_chunks")).scalar_one(),
        )
        database_documents = connection.execute(
            text("SELECT document_key, version, category, rule_params FROM app.policy_documents")
        ).mappings().all()

    assert first_counts == second_counts == (
        len(expected_documents),
        sum(len(document.sections) for document in expected_documents),
    )
    expected_parameters = {
        (document.document_key, document.version, document.category): document.rule_params
        for document in expected_documents
    }
    actual_parameters = {
        (row["document_key"], row["version"], row["category"]): row["rule_params"]
        for row in database_documents
    }
    assert actual_parameters == expected_parameters


def test_policy_chunks_match_source_sections_and_have_no_embedding_column(
    migrated_engine: Engine,
) -> None:
    source_documents = tuple(
        parse_policy_file(path) for path in document_paths(DOCUMENTS_DIRECTORY)
    )
    _ingest(migrated_engine)

    with migrated_engine.connect() as connection:
        chunks = connection.execute(
            text(
                """
                SELECT policy_documents.document_key, policy_documents.version,
                       policy_chunks.section_ref, policy_chunks.content, policy_chunks.metadata
                FROM app.policy_chunks
                JOIN app.policy_documents ON policy_documents.id = policy_chunks.document_id
                """
            )
        ).mappings().all()
        column_definitions = {
            row["column_name"]: (row["column_type"], row["is_nullable"], row["is_generated"])
            for row in connection.execute(
                text(
                    """
                    SELECT attribute.attname AS column_name,
                           pg_catalog.format_type(attribute.atttypid, attribute.atttypmod)
                               AS column_type,
                           NOT attribute.attnotnull AS is_nullable,
                           attribute.attgenerated AS is_generated
                    FROM pg_catalog.pg_attribute AS attribute
                    JOIN pg_catalog.pg_class AS relation
                      ON relation.oid = attribute.attrelid
                    JOIN pg_catalog.pg_namespace AS namespace
                      ON namespace.oid = relation.relnamespace
                    WHERE namespace.nspname = 'app'
                      AND relation.relname = 'policy_chunks'
                      AND attribute.attnum > 0
                      AND NOT attribute.attisdropped
                    """
                )
            ).mappings()
        }

    expected_chunks = {
        (document.document_key, document.version, section.reference): section.content
        for document in source_documents
        for section in document.sections
    }
    actual_chunks = {
        (row["document_key"], row["version"], row["section_ref"]): row["content"] for row in chunks
    }
    assert actual_chunks == expected_chunks
    for row in chunks:
        assert row["metadata"] == {
            "document_key": row["document_key"],
            "version": row["version"],
            "category": next(
                document.category
                for document in source_documents
                if document.document_key == row["document_key"]
                and document.version == row["version"]
            ),
        }
    assert column_definitions["embedding"] == ("vector(2048)", True, "")
    assert column_definitions["search_vector"] == ("tsvector", False, "s")
