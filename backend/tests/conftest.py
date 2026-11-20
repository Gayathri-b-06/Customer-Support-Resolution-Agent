"""Shared safety checks for backend tests."""

import os
from collections.abc import Callable, Sequence

import pytest
from sqlalchemy import Engine

from app.clients.embedding_client import EmbeddingInputType
from scripts.ingest_policies import ingest_policies_with_embeddings


class SyntheticPolicyEmbeddingProvider:
    """Give test policy chunks the same deterministic vector for retrieval tests."""

    def __init__(self, model: str) -> None:
        self.model = model

    def embed_many(
        self, texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[tuple[float, ...], ...]:
        del input_type
        return tuple(tuple(0.01 for _ in range(2048)) for _ in texts)

    def close(self) -> None:
        return None


@pytest.fixture(scope="session")
def ingest_synthetic_policy_citations() -> Callable[[Engine, str], None]:
    """Ingest policy text and deterministic vectors in the guarded test database."""

    def ingest(engine: Engine, model: str) -> None:
        result = ingest_policies_with_embeddings(
            engine, SyntheticPolicyEmbeddingProvider(model)
        )
        assert result.chunks_saved > 0
        assert result.chunks_embedded == result.chunks_saved

    return ingest


def pytest_sessionstart(session: pytest.Session) -> None:
    del session
    database_url = os.environ.get("DATABASE_URL")
    test_database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url and test_database_url and database_url == test_database_url:
        raise pytest.UsageError("TEST_DATABASE_URL must not equal DATABASE_URL")
