"""Ingest synthetic policy files without embeddings or search columns."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import Connection, Engine, create_engine, text

from app.config import Settings
from app.policies.policy_documents import (
    PolicyDocument,
    document_paths,
    parse_policy_file,
    validate_policy_set,
)

DOCUMENTS_DIRECTORY = Path(__file__).resolve().parents[1] / "app" / "policies" / "documents"


def load_policy_documents(
    documents_directory: Path = DOCUMENTS_DIRECTORY,
) -> tuple[PolicyDocument, ...]:
    """Load and validate files before any database write can begin."""
    documents = tuple(parse_policy_file(path) for path in document_paths(documents_directory))
    validate_policy_set(documents)
    return documents


def ingest_policies(
    connection: Connection,
    documents: tuple[PolicyDocument, ...] | None = None,
) -> None:
    """Create only missing documents and sections so a rerun is safe and repeatable."""
    for document in documents or load_policy_documents():
        document_id = _document_id(connection, document)
        for section in document.sections:
            _insert_chunk(connection, document_id, document, section.reference, section.content)


def _document_id(connection: Connection, document: PolicyDocument) -> object:
    connection.execute(
        text(
            """
            INSERT INTO app.policy_documents (
                document_key, version, category, effective_from, effective_to, source_uri,
                rule_params
            )
            SELECT :document_key, :version, :category, :effective_from, :effective_to,
                   :source_reference, CAST(:rule_params AS jsonb)
            WHERE NOT EXISTS (
                SELECT 1 FROM app.policy_documents
                WHERE document_key = :document_key AND version = :version
            )
            """
        ),
        {
            "document_key": document.document_key,
            "version": document.version,
            "category": document.category,
            "effective_from": document.effective_from,
            "effective_to": document.effective_to,
            "source_reference": document.source_reference,
            "rule_params": json.dumps(document.rule_params),
        },
    )
    return connection.execute(
        text(
            """
            SELECT id FROM app.policy_documents
            WHERE document_key = :document_key AND version = :version
            """
        ),
        {"document_key": document.document_key, "version": document.version},
    ).scalar_one()


def _insert_chunk(
    connection: Connection,
    document_id: object,
    document: PolicyDocument,
    section_reference: str,
    content: str,
) -> None:
    connection.execute(
        text(
            """
            INSERT INTO app.policy_chunks (document_id, section_ref, content, metadata)
            SELECT :document_id, :section_ref, :content, CAST(:metadata AS jsonb)
            WHERE NOT EXISTS (
                SELECT 1 FROM app.policy_chunks
                WHERE document_id = :document_id AND section_ref = :section_ref
            )
            """
        ),
        {
            "document_id": document_id,
            "section_ref": section_reference,
            "content": content,
            "metadata": json.dumps(
                {
                    "document_key": document.document_key,
                    "version": document.version,
                    "category": document.category,
                }
            ),
        },
    )


def main() -> None:
    """Ingest to the configured development database only when the owner runs this module."""
    settings = Settings()  # type: ignore[call-arg]
    engine: Engine = create_engine(settings.database_url.get_secret_value())
    try:
        with engine.begin() as connection:
            ingest_policies(connection)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
