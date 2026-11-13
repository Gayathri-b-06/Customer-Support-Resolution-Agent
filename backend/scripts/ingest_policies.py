"""Persist synthetic policy text, then fill embeddings in separate bounded batches."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from sqlalchemy import Connection, Engine, create_engine, text

from app.clients.embedding_client import EMBEDDING_BATCH_SIZE, EmbeddingClient, EmbeddingProvider
from app.clients.errors import ProviderClientError
from app.config import get_settings
from app.policies.policy_documents import (
    PolicyDocument,
    document_paths,
    parse_policy_file,
    validate_policy_set,
)

DOCUMENTS_DIRECTORY = Path(__file__).resolve().parents[1] / "app" / "policies" / "documents"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PolicyIngestionResult:
    documents_saved: int
    chunks_saved: int
    chunks_embedded: int
    embedding_error_code: str | None = None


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
    """Save stable document/section identities; unchanged text is not rewritten."""
    for document in documents or load_policy_documents():
        document_id = _document_id(connection, document)
        for section in document.sections:
            _upsert_chunk(connection, document_id, document, section.reference, section.content)


def ingest_policies_with_embeddings(
    engine: Engine,
    embedding_client: EmbeddingProvider | None,
    documents: tuple[PolicyDocument, ...] | None = None,
) -> PolicyIngestionResult:
    """Commit source text first; embedding failure leaves it safely stored for a rerun."""
    loaded_documents = documents or load_policy_documents()
    with engine.begin() as connection:
        ingest_policies(connection, loaded_documents)

    embedded_count = 0
    embedding_error_code: str | None = None
    if embedding_client is not None:
        embedded_count, embedding_error_code = _embed_missing_chunks(engine, embedding_client)

    with engine.connect() as connection:
        document_count = int(
            connection.execute(text("SELECT count(*) FROM app.policy_documents")).scalar_one()
        )
        chunk_count = int(
            connection.execute(text("SELECT count(*) FROM app.policy_chunks")).scalar_one()
        )
    return PolicyIngestionResult(
        documents_saved=document_count,
        chunks_saved=chunk_count,
        chunks_embedded=embedded_count,
        embedding_error_code=embedding_error_code,
    )


def _embed_missing_chunks(
    engine: Engine, embedding_client: EmbeddingProvider
) -> tuple[int, str | None]:
    with engine.connect() as connection:
        candidates = tuple(
            connection.execute(
                text(
                    """
                    SELECT chunk.id, chunk.content
                    FROM app.policy_chunks AS chunk
                    WHERE chunk.embedding IS NULL
                    ORDER BY chunk.document_id, chunk.section_ref, chunk.id
                    """
                )
            ).all()
        )

    embedded_count = 0
    for start in range(0, len(candidates), EMBEDDING_BATCH_SIZE):
        batch = candidates[start : start + EMBEDDING_BATCH_SIZE]
        try:
            vectors = embedding_client.embed_many(
                tuple(cast(str, row.content) for row in batch), input_type="passage"
            )
        except ProviderClientError as error:
            logger.warning(
                "Policy text remains saved; embedding batch failed",
                extra={"code": error.code},
            )
            return embedded_count, error.code

        with engine.begin() as connection:
            for row, vector in zip(batch, vectors, strict=True):
                vector_literal = "[" + ",".join(repr(value) for value in vector) + "]"
                connection.execute(
                    text(
                        """
                        UPDATE app.policy_chunks
                        SET embedding = CAST(:embedding AS vector(2048)),
                            metadata = COALESCE(metadata, '{}'::jsonb)
                                       || CAST(:embedding_metadata AS jsonb)
                        WHERE id = :id AND embedding IS NULL
                        """
                    ),
                    {
                        "embedding": vector_literal,
                        "embedding_metadata": json.dumps(
                            {"embedding_model": embedding_client.model}
                        ),
                        "id": row.id,
                    },
                )
        embedded_count += len(batch)
    return embedded_count, None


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


def _upsert_chunk(
    connection: Connection,
    document_id: object,
    document: PolicyDocument,
    section_reference: str,
    content: str,
) -> None:
    metadata = json.dumps(
        {
            "document_key": document.document_key,
            "version": document.version,
            "category": document.category,
        }
    )
    existing = connection.execute(
        text(
            """
            SELECT id, content FROM app.policy_chunks
            WHERE document_id = :document_id AND section_ref = :section_ref
            ORDER BY id LIMIT 1
            """
        ),
        {"document_id": document_id, "section_ref": section_reference},
    ).first()
    if existing is None:
        connection.execute(
            text(
                """
                INSERT INTO app.policy_chunks (document_id, section_ref, content, metadata)
                VALUES (:document_id, :section_ref, :content, CAST(:metadata AS jsonb))
                """
            ),
            {
                "document_id": document_id,
                "section_ref": section_reference,
                "content": content,
                "metadata": metadata,
            },
        )
    elif existing.content != content:
        connection.execute(
            text(
                """
                UPDATE app.policy_chunks
                SET content = :content,
                    metadata = CAST(:metadata AS jsonb),
                    embedding = NULL
                WHERE id = :id
                """
            ),
            {"content": content, "metadata": metadata, "id": existing.id},
        )


def main() -> None:
    """Ingest to the configured database only when the owner explicitly runs this module."""
    settings = get_settings()
    engine: Engine = create_engine(settings.database_url.get_secret_value())
    try:
        client: EmbeddingClient | None = None
        if settings.nvidia_api_key is not None and settings.embedding_model:
            client = EmbeddingClient(
                settings.nvidia_api_key,
                settings.embedding_model,
                settings.provider_timeout_seconds,
            )
        try:
            result = ingest_policies_with_embeddings(engine, client)
            if result.embedding_error_code is not None:
                logger.warning(
                    "Policy text is ingested; embeddings can be retried later",
                    extra={"code": result.embedding_error_code},
                )
        finally:
            if client is not None:
                client.close()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
