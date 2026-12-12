"""Guarded PostgreSQL tests for policy ingestion and version-scoped retrieval."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from typing import cast
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.clients.embedding_client import EmbeddingInputType, EmbeddingVector
from app.clients.errors import EmbeddingUnavailableError
from app.domain.enums import ComplaintCategory, EligibilityOutcome, ReasonCode
from app.policies import retrieval as retrieval_module
from app.policies.retrieval import (
    RETRIEVAL_RESULT_COUNT,
    retrieve_policy,
)
from app.workflows.routing import apply_policy_retrieval_gate
from scripts.ingest_policies import (
    ingest_policies,
    ingest_policies_with_embeddings,
)
from scripts.ingest_policies import (
    load_policy_documents as load_documents,
)

pytestmark = pytest.mark.integration

TEST_MODEL = "synthetic-embedding-model"
CUSTOMER_REFUND_REQUEST = (
    "I would like to request a refund for this order. The return has been received "
    "and inspection has passed. Please process my refund."
)


class StubEmbeddingProvider:
    model = TEST_MODEL

    def __init__(self, vector: EmbeddingVector | None = None, *, fail: bool = False) -> None:
        self.vector = vector or tuple(0.25 for _ in range(2048))
        self.fail = fail
        self.input_types: list[EmbeddingInputType] = []
        self.batch_sizes: list[int] = []

    def embed_many(
        self, texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[EmbeddingVector, ...]:
        self.input_types.append(input_type)
        self.batch_sizes.append(len(texts))
        if self.fail:
            raise EmbeddingUnavailableError
        return tuple(self.vector for _text in texts)


def _insert_active_refund_document(engine: Engine) -> tuple[UUID, UUID, UUID, UUID]:
    with engine.begin() as connection:
        document_id = cast(
            UUID,
            connection.execute(
                text(
                    """
                    INSERT INTO app.policy_documents (
                        document_key, version, category, effective_from, rule_params
                    )
                    VALUES (
                        'refund-eligibility', 'synthetic-v1', 'refund_request',
                        '2020-01-01 00:00:00+05:30', '{}'
                    )
                    RETURNING id
                    """
                )
            ).scalar_one(),
        )
        ids: list[UUID] = []
        passages = (
            ("keyword-a", "refund return boundary"),
            ("both", "refund refund return return boundary boundary"),
            ("vector-only", "unrelated semantic passage"),
        )
        vectors = (
            "[0,1," + ",".join("0" for _ in range(2046)) + "]",
            "[0.8,0.6," + ",".join("0" for _ in range(2046)) + "]",
            "[1,0," + ",".join("0" for _ in range(2046)) + "]",
        )
        for (section, content), vector in zip(passages, vectors, strict=True):
            ids.append(
                cast(
                    UUID,
                    connection.execute(
                        text(
                            """
                            INSERT INTO app.policy_chunks (
                                document_id, section_ref, content, metadata, embedding
                            )
                            VALUES (
                                :document_id, :section, :content,
                                CAST(:metadata AS jsonb), CAST(:embedding AS vector(2048))
                            )
                            RETURNING id
                            """
                        ),
                        {
                            "document_id": document_id,
                            "section": section,
                            "content": content,
                            "metadata": json.dumps({"embedding_model": TEST_MODEL}),
                            "embedding": vector,
                        },
                    ).scalar_one(),
                )
            )
        connection.execute(
            text("UPDATE app.policy_chunks SET embedding = NULL WHERE id = :id"),
            {"id": ids[0]},
        )
    return document_id, ids[0], ids[1], ids[2]


def _add_v2_embeddings(engine: Engine) -> None:
    with engine.begin() as connection:
        document_id = connection.execute(
            text(
                "SELECT id FROM app.policy_documents "
                "WHERE document_key = 'refund-eligibility' AND version = 'v2'"
            )
        ).scalar_one()
        connection.execute(
            text(
                "UPDATE app.policy_chunks SET embedding = CAST(:embedding AS vector(2048)), "
                "metadata = metadata || CAST(:metadata AS jsonb) WHERE document_id = :document_id"
            ),
            {
                "embedding": "[" + ",".join("0.1" for _ in range(2048)) + "]",
                "metadata": json.dumps({"embedding_model": TEST_MODEL}),
                "document_id": document_id,
            },
        )


def test_refund_request_retrieves_v2_passage_with_embeddings(
    migrated_engine: Engine,
) -> None:
    with migrated_engine.begin() as connection:
        ingest_policies(connection, load_documents())
    _add_v2_embeddings(migrated_engine)

    provider = StubEmbeddingProvider()
    with migrated_engine.begin() as connection:
        result = retrieve_policy(
            connection,
            provider,
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 9, 25),
            query=CUSTOMER_REFUND_REQUEST,
        )

    assert result.passages
    assert {passage.version for passage in result.passages} == {"v2"}
    assert provider.input_types == ["query"]


def test_refund_request_uses_relevant_keyword_fallback_without_embeddings(
    migrated_engine: Engine,
) -> None:
    with migrated_engine.begin() as connection:
        ingest_policies(connection, load_documents())
        provider = StubEmbeddingProvider()
        result = retrieve_policy(
            connection,
            provider,
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 9, 25),
            query=CUSTOMER_REFUND_REQUEST,
        )

    assert result.passages
    assert {passage.version for passage in result.passages} == {"v2"}
    assert result.keyword_only
    assert provider.input_types == []


def test_refund_request_uses_keyword_fallback_when_vector_search_fails(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with migrated_engine.begin() as connection:
        ingest_policies(connection, load_documents())
    _add_v2_embeddings(migrated_engine)

    def fail_vector_search(*_args: object, **_kwargs: object) -> tuple[object, ...]:
        raise SQLAlchemyError("synthetic vector query failure")

    monkeypatch.setattr(retrieval_module, "search_policy_vectors", fail_vector_search)
    provider = StubEmbeddingProvider()
    with migrated_engine.begin() as connection:
        result = retrieve_policy(
            connection,
            provider,
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 9, 25),
            query=CUSTOMER_REFUND_REQUEST,
        )

    assert result.passages
    assert {passage.version for passage in result.passages} == {"v2"}
    assert result.keyword_only
    assert provider.input_types == ["query"]


def test_refund_request_without_relevant_passage_still_escalates(
    migrated_engine: Engine,
) -> None:
    with migrated_engine.begin() as connection:
        ingest_policies(connection, load_documents())
        result = retrieve_policy(
            connection,
            StubEmbeddingProvider(),
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 9, 25),
            query="quasar telescope asteroid",
        )

    assert result.passages == ()
    assert apply_policy_retrieval_gate(EligibilityOutcome.ELIGIBLE, result.passages) == (
        EligibilityOutcome.ESCALATE,
        ReasonCode.POLICY_NOT_FOUND,
    )


def test_retrieval_fuses_keyword_and_vector_ranks_with_citations(
    migrated_engine: Engine,
) -> None:
    _document_id, _keyword_id, both_id, _vector_id = _insert_active_refund_document(
        migrated_engine
    )
    provider = StubEmbeddingProvider(
        tuple([1.0, 0.0] + [0.0] * 2046)
    )

    with migrated_engine.begin() as connection:
        result = retrieve_policy(
            connection,
            provider,
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 11, 1),
            query="refund return boundary",
        )

    assert result.reason_code is None
    assert result.keyword_only is False
    assert result.passages[0].section == "both"
    assert result.passages[0].document == "refund-eligibility"
    assert result.passages[0].version == "synthetic-v1"
    assert result.passages[0].content == "refund refund return return boundary boundary"
    assert len(result.passages) <= RETRIEVAL_RESULT_COUNT
    assert provider.input_types == ["query"]
    assert both_id is not None


def test_policy_date_and_category_filter_versions_and_missing_policy(
    migrated_engine: Engine,
) -> None:
    documents = load_documents()
    with migrated_engine.begin() as connection:
        ingest_policies(connection, documents)
        older = retrieve_policy(
            connection,
            StubEmbeddingProvider(),
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2024, 12, 31),
            query="return calendar days delivery",
        )
        newer = retrieve_policy(
            connection,
            StubEmbeddingProvider(),
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2025, 1, 1),
            query="return calendar days delivery",
        )
        order_status = retrieve_policy(
            connection,
            StubEmbeddingProvider(),
            category=ComplaintCategory.ORDER_STATUS,
            policy_date=date(2026, 11, 1),
            query="shipment details",
        )
        damaged_item = retrieve_policy(
            connection,
            StubEmbeddingProvider(),
            category=ComplaintCategory.DAMAGED_ITEM,
            policy_date=date(2026, 11, 1),
            query="delivery",
        )
        missing_provider = StubEmbeddingProvider()
        missing = retrieve_policy(
            connection,
            missing_provider,
            category=ComplaintCategory.DAMAGED_ITEM,
            policy_date=date(1900, 1, 1),
            query="damage report",
        )

    assert {passage.version for passage in older.passages} == {"v1"}
    assert {passage.version for passage in newer.passages} == {"v2"}
    assert {passage.document for passage in order_status.passages} == {"shipping-delays"}
    assert {passage.document for passage in damaged_item.passages} == {
        "damaged-products",
        "exceptions-human-review",
    }
    assert missing.passages == ()
    assert missing.reason_code is ReasonCode.POLICY_NOT_FOUND
    assert missing_provider.input_types == []
    assert older.keyword_only and newer.keyword_only and order_status.keyword_only
    assert damaged_item.keyword_only


def test_keyword_only_fallback_for_missing_embeddings_and_provider_failure(
    migrated_engine: Engine,
) -> None:
    with migrated_engine.begin() as connection:
        ingest_policies(connection, load_documents())
        no_vectors_provider = StubEmbeddingProvider()
        no_vectors = retrieve_policy(
            connection,
            no_vectors_provider,
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 11, 1),
            query="return calendar days delivery",
        )

    assert no_vectors.keyword_only
    assert no_vectors.passages
    assert no_vectors_provider.input_types == []

    with migrated_engine.begin() as connection:
        document_id = connection.execute(
            text(
                "SELECT id FROM app.policy_documents "
                "WHERE document_key = 'refund-eligibility' AND version = 'v2'"
            )
        ).scalar_one()
        connection.execute(
            text(
                "UPDATE app.policy_chunks SET embedding = CAST(:embedding AS vector(2048)), "
                "metadata = CAST(:metadata AS jsonb) WHERE document_id = :document_id"
            ),
            {
                "embedding": "[" + ",".join("0.1" for _ in range(2048)) + "]",
                "metadata": json.dumps({"embedding_model": TEST_MODEL}),
                "document_id": document_id,
            },
        )
        failing_provider = StubEmbeddingProvider(fail=True)
        failed = retrieve_policy(
            connection,
            failing_provider,
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 11, 1),
            query="return calendar days delivery",
        )

    assert failed.keyword_only
    assert failed.passages
    assert failing_provider.input_types == ["query"]


def test_vector_database_failure_uses_keyword_results(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _insert_active_refund_document(migrated_engine)

    def fail_vector_search(*_args: object, **_kwargs: object) -> tuple[object, ...]:
        raise SQLAlchemyError("synthetic vector query failure")

    monkeypatch.setattr(retrieval_module, "search_policy_vectors", fail_vector_search)
    with migrated_engine.begin() as connection:
        result = retrieve_policy(
            connection,
            StubEmbeddingProvider(tuple([1.0, 0.0] + [0.0] * 2046)),
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 11, 1),
            query="refund return boundary",
        )

    assert result.keyword_only
    assert result.passages
    assert result.passages[0].document == "refund-eligibility"


def test_matching_keyword_chunks_without_vectors_mark_keyword_only(migrated_engine: Engine) -> None:
    _document_id, keyword_id, both_id, _vector_id = _insert_active_refund_document(migrated_engine)
    with migrated_engine.begin() as connection:
        connection.execute(
            text("UPDATE app.policy_chunks SET embedding = NULL WHERE id = :id"),
            {"id": both_id},
        )
        provider = StubEmbeddingProvider()
        result = retrieve_policy(
            connection,
            provider,
            category=ComplaintCategory.REFUND_REQUEST,
            policy_date=date(2026, 11, 1),
            query="refund return boundary",
        )

    assert keyword_id is not None
    assert result.keyword_only
    assert result.passages
    assert provider.input_types == []


def test_ingestion_rerun_skips_unchanged_text_fills_missing_vectors_and_updates_changes(
    migrated_engine: Engine,
) -> None:
    documents = load_documents()
    provider = StubEmbeddingProvider()
    first = ingest_policies_with_embeddings(migrated_engine, provider, documents)
    original_calls = len(provider.batch_sizes)

    repeated = ingest_policies_with_embeddings(migrated_engine, provider, documents)
    assert repeated.chunks_embedded == 0
    assert len(provider.batch_sizes) == original_calls

    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE app.policy_chunks SET embedding = NULL "
                "WHERE id = (SELECT id FROM app.policy_chunks ORDER BY id LIMIT 1)"
            )
        )
    refilled = ingest_policies_with_embeddings(migrated_engine, provider, documents)
    assert refilled.chunks_embedded == 1

    changed_first = replace(
        documents[0],
        sections=(replace(documents[0].sections[0], content="Updated synthetic policy text"),)
        + documents[0].sections[1:],
    )
    changed_documents = (changed_first, *documents[1:])
    updated = ingest_policies_with_embeddings(migrated_engine, provider, changed_documents)

    assert first.documents_saved == updated.documents_saved
    assert first.chunks_saved == updated.chunks_saved
    assert updated.chunks_embedded == 1
    assert provider.input_types
    assert set(provider.input_types) == {"passage"}
    with migrated_engine.connect() as connection:
        changed_text = connection.execute(
            text(
                """
                SELECT chunk.content
                FROM app.policy_chunks AS chunk
                JOIN app.policy_documents AS document ON document.id = chunk.document_id
                WHERE document.document_key = :document_key
                  AND document.version = :version
                  AND chunk.section_ref = :section
                """
            ),
            {
                "document_key": changed_first.document_key,
                "version": changed_first.version,
                "section": changed_first.sections[0].reference,
            },
        ).scalar_one()
    assert changed_text == "Updated synthetic policy text"


def test_embedding_failure_does_not_undo_policy_text_ingestion(migrated_engine: Engine) -> None:
    provider = StubEmbeddingProvider(fail=True)
    result = ingest_policies_with_embeddings(migrated_engine, provider, load_documents())

    assert result.embedding_error_code == "EMBEDDING_UNAVAILABLE"
    assert result.documents_saved == len(load_documents())
    assert result.chunks_saved > 0
    assert result.chunks_embedded == 0
    with migrated_engine.connect() as connection:
        text_count = connection.execute(text("SELECT count(*) FROM app.policy_chunks")).scalar_one()
        vector_count = connection.execute(
            text("SELECT count(*) FROM app.policy_chunks WHERE embedding IS NOT NULL")
        ).scalar_one()
    assert text_count == result.chunks_saved
    assert vector_count == 0
