"""Query-only PostgreSQL operations for version-scoped policy retrieval."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import cast
from uuid import UUID

from sqlalchemy import Connection, bindparam, text
from sqlalchemy.engine import RowMapping

_RELAXED_QUERY = """
to_tsquery(
    'english',
    COALESCE(
        (
            SELECT string_agg(quote_literal(term), ' | ')
            FROM unnest(tsvector_to_array(to_tsvector('english', :query))) AS terms(term)
        ),
        ''
    )
)
"""


@dataclass(frozen=True)
class PolicyChunkMatch:
    chunk_id: UUID
    document: str
    version: str
    section: str
    content: str


def find_applicable_documents(
    connection: Connection,
    *,
    document_key: str,
    category: str,
    policy_date: date,
) -> tuple[UUID, ...]:
    rows = connection.execute(
        text(
            """
            SELECT id FROM app.policy_documents
            WHERE document_key = :document_key
              AND category = :category
              AND (effective_from AT TIME ZONE 'Asia/Kolkata')::date <= :policy_date
              AND (
                    effective_to IS NULL
                    OR (effective_to AT TIME ZONE 'Asia/Kolkata')::date > :policy_date
              )
            ORDER BY effective_from, id
            """
        ),
        {"document_key": document_key, "category": category, "policy_date": policy_date},
    ).scalars()
    return tuple(rows)


def search_policy_keywords(
    connection: Connection, *, document_ids: Sequence[UUID], query: str, limit: int
) -> tuple[PolicyChunkMatch, ...]:
    strict_statement = text(
        """
        SELECT chunk.id AS chunk_id, document.document_key AS document,
               document.version, chunk.section_ref AS section, chunk.content
        FROM app.policy_chunks AS chunk
        JOIN app.policy_documents AS document ON document.id = chunk.document_id
        WHERE chunk.document_id IN :document_ids
          AND chunk.search_vector @@ plainto_tsquery('english', :query)
        ORDER BY ts_rank_cd(
                     chunk.search_vector,
                     plainto_tsquery('english', :query)
                 ) DESC,
                 chunk.id
        LIMIT :limit
        """
    ).bindparams(bindparam("document_ids", expanding=True))
    rows = connection.execute(
        strict_statement,
        {"document_ids": tuple(document_ids), "query": query, "limit": limit},
    ).mappings()
    strict_matches = tuple(_match(row) for row in rows)
    if strict_matches:
        return strict_matches

    relaxed_statement = text(
        f"""
        WITH query_terms AS (SELECT {_RELAXED_QUERY} AS tsquery)
        SELECT chunk.id AS chunk_id, document.document_key AS document,
               document.version, chunk.section_ref AS section, chunk.content
        FROM app.policy_chunks AS chunk
        JOIN app.policy_documents AS document ON document.id = chunk.document_id
        CROSS JOIN query_terms
        WHERE chunk.document_id IN :document_ids
          AND chunk.search_vector @@ query_terms.tsquery
        ORDER BY ts_rank_cd(chunk.search_vector, query_terms.tsquery) DESC, chunk.id
        LIMIT :limit
        """
    ).bindparams(bindparam("document_ids", expanding=True))
    rows = connection.execute(
        relaxed_statement,
        {"document_ids": tuple(document_ids), "query": query, "limit": limit},
    ).mappings()
    return tuple(_match(row) for row in rows)


def policy_has_embeddings(
    connection: Connection, *, document_ids: Sequence[UUID], model: str
) -> bool:
    statement = text(
        """
        SELECT EXISTS (
            SELECT 1 FROM app.policy_chunks
            WHERE document_id IN :document_ids
              AND embedding IS NOT NULL
              AND metadata ->> 'embedding_model' = :model
        )
        """
    ).bindparams(bindparam("document_ids", expanding=True))
    return bool(
        connection.execute(
            statement,
            {"document_ids": tuple(document_ids), "model": model},
        ).scalar_one()
    )


def keyword_matches_have_embeddings(
    connection: Connection, *, document_ids: Sequence[UUID], model: str, query: str
) -> bool:
    statement = text(
        f"""
        SELECT EXISTS (
            SELECT 1 FROM app.policy_chunks
            WHERE document_id IN :document_ids
              AND search_vector @@ ({_RELAXED_QUERY})
              AND embedding IS NOT NULL
              AND metadata ->> 'embedding_model' = :model
        )
        """
    ).bindparams(bindparam("document_ids", expanding=True))
    return bool(
        connection.execute(
            statement,
            {"document_ids": tuple(document_ids), "model": model, "query": query},
        ).scalar_one()
    )


def search_policy_vectors(
    connection: Connection,
    *,
    document_ids: Sequence[UUID],
    model: str,
    query_vector: tuple[float, ...],
    limit: int,
) -> tuple[PolicyChunkMatch, ...]:
    literal = "[" + ",".join(repr(value) for value in query_vector) + "]"
    statement = text(
        """
        SELECT chunk.id AS chunk_id, document.document_key AS document,
               document.version, chunk.section_ref AS section, chunk.content
        FROM app.policy_chunks AS chunk
        JOIN app.policy_documents AS document ON document.id = chunk.document_id
        WHERE chunk.document_id IN :document_ids
          AND chunk.embedding IS NOT NULL
          AND chunk.metadata ->> 'embedding_model' = :model
        ORDER BY chunk.embedding <=> CAST(:query_vector AS vector(2048)), chunk.id
        LIMIT :limit
        """
    ).bindparams(bindparam("document_ids", expanding=True))
    with connection.begin_nested():
        rows = connection.execute(
            statement,
            {
                "document_ids": tuple(document_ids),
                "model": model,
                "query_vector": literal,
                "limit": limit,
            },
        ).mappings()
        return tuple(_match(row) for row in rows)


def _match(row: RowMapping) -> PolicyChunkMatch:
    return PolicyChunkMatch(
        chunk_id=cast(UUID, row["chunk_id"]),
        document=cast(str, row["document"]),
        version=cast(str, row["version"]),
        section=cast(str, row["section"]),
        content=cast(str, row["content"]),
    )
