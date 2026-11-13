"""Version-scoped hybrid retrieval; policy text remains untrusted data (R13)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Final
from uuid import UUID

from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.clients.embedding_client import EmbeddingProvider
from app.clients.errors import ProviderClientError
from app.db.repositories.policy_retrieval_repository import (
    PolicyChunkMatch,
    find_applicable_documents,
    keyword_matches_have_embeddings,
    policy_has_embeddings,
    search_policy_keywords,
    search_policy_vectors,
)
from app.domain.enums import ComplaintCategory, ReasonCode
from app.services.policy_params import PRIMARY_POLICY_KEYS

RRF_K = 60
RETRIEVAL_RESULT_COUNT = 5
SUPPLEMENTAL_POLICY_SPECS: Final[dict[ComplaintCategory, tuple[tuple[str, str], ...]]] = {
    ComplaintCategory.DAMAGED_ITEM: (("exceptions-human-review", "refund_request"),),
}
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievedPolicyPassage:
    document: str
    version: str
    section: str
    content: str


@dataclass(frozen=True)
class PolicyRetrievalResult:
    passages: tuple[RetrievedPolicyPassage, ...]
    reason_code: ReasonCode | None = None
    keyword_only: bool = False


def retrieve_policy(
    connection: Connection,
    embedding_client: EmbeddingProvider,
    *,
    category: ComplaintCategory,
    policy_date: date,
    query: str,
) -> PolicyRetrievalResult:
    """Search only the code-selected primary policy active on the supplied policy date."""
    if not query.strip():
        raise ValueError("Policy retrieval query must not be empty")

    primary_ids = find_applicable_documents(
        connection,
        document_key=PRIMARY_POLICY_KEYS[category],
        category=category.value,
        policy_date=policy_date,
    )
    if not primary_ids:
        return PolicyRetrievalResult((), reason_code=ReasonCode.POLICY_NOT_FOUND)
    if len(primary_ids) > 1:
        return PolicyRetrievalResult((), reason_code=ReasonCode.POLICY_CONFLICT)

    document_ids = [primary_ids[0]]
    for document_key, document_category in SUPPLEMENTAL_POLICY_SPECS.get(category, ()):
        supplemental_ids = find_applicable_documents(
            connection,
            document_key=document_key,
            category=document_category,
            policy_date=policy_date,
        )
        if len(supplemental_ids) > 1:
            return PolicyRetrievalResult((), reason_code=ReasonCode.POLICY_CONFLICT)
        if not supplemental_ids:
            return PolicyRetrievalResult((), reason_code=ReasonCode.POLICY_NOT_FOUND)
        document_ids.append(supplemental_ids[0])

    selected_document_ids = tuple(document_ids)
    keyword_matches = search_policy_keywords(
        connection,
        document_ids=selected_document_ids,
        query=query,
        limit=RETRIEVAL_RESULT_COUNT,
    )
    if not policy_has_embeddings(
        connection, document_ids=selected_document_ids, model=embedding_client.model
    ):
        return _keyword_result(keyword_matches, keyword_only=True)
    if keyword_matches and not keyword_matches_have_embeddings(
            connection,
            document_ids=selected_document_ids,
            model=embedding_client.model,
            query=query,
    ):
        return _keyword_result(keyword_matches, keyword_only=True)

    try:
        query_vector = embedding_client.embed_many((query,), input_type="query")[0]
    except ProviderClientError as error:
        logger.warning(
            "Policy embedding failed; using keyword results",
            extra={"code": error.code},
        )
        return _keyword_result(keyword_matches, keyword_only=True)

    try:
        vector_matches = search_policy_vectors(
            connection,
            document_ids=selected_document_ids,
            model=embedding_client.model,
            query_vector=query_vector,
            limit=RETRIEVAL_RESULT_COUNT,
        )
    except SQLAlchemyError:
        logger.warning(
            "Policy vector search failed; using keyword results",
            extra={"code": "VECTOR_SEARCH_FAILED"},
        )
        return _keyword_result(keyword_matches, keyword_only=True)

    return PolicyRetrievalResult(
        _reciprocal_rank_fusion(keyword_matches, vector_matches)
    )


def _keyword_result(
    matches: tuple[PolicyChunkMatch, ...], *, keyword_only: bool
) -> PolicyRetrievalResult:
    return PolicyRetrievalResult(
        tuple(_passage(match) for match in matches), keyword_only=keyword_only
    )


def _reciprocal_rank_fusion(
    keyword_matches: tuple[PolicyChunkMatch, ...],
    vector_matches: tuple[PolicyChunkMatch, ...],
) -> tuple[RetrievedPolicyPassage, ...]:
    scores: dict[UUID, float] = {}
    passages: dict[UUID, PolicyChunkMatch] = {}
    for ranked_matches in (keyword_matches, vector_matches):
        for rank, match in enumerate(ranked_matches, start=1):
            scores[match.chunk_id] = scores.get(match.chunk_id, 0.0) + 1.0 / (RRF_K + rank)
            passages[match.chunk_id] = match

    ranked = sorted(
        passages.values(),
        key=lambda match: (-scores[match.chunk_id], match.section, match.chunk_id.hex),
    )
    return tuple(_passage(match) for match in ranked[:RETRIEVAL_RESULT_COUNT])


def _passage(match: PolicyChunkMatch) -> RetrievedPolicyPassage:
    return RetrievedPolicyPassage(
        document=match.document,
        version=match.version,
        section=match.section,
        content=match.content,
    )
