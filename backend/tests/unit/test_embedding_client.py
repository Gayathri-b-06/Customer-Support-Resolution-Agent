"""Stubbed HTTP tests for the bounded NVIDIA embedding client."""

from __future__ import annotations

from collections.abc import Callable
from json import loads
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.clients.embedding_client import (
    EMBEDDING_BATCH_SIZE,
    EMBEDDING_DIMENSIONS,
    EMBEDDING_PACING_SECONDS,
    EmbeddingClient,
    EmbeddingInputType,
)
from app.clients.errors import EmbeddingResponseInvalidError, EmbeddingUnavailableError

FAKE_KEY = SecretStr("synthetic-embedding-key-for-tests-only")


def _noop_sleep(_seconds: float) -> None:
    return None


def _payload(count: int) -> dict[str, object]:
    return {
        "data": [
            {"index": index, "embedding": [0.25] * EMBEDDING_DIMENSIONS}
            for index in range(count)
        ]
    }


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    sleep: Callable[[float], None] | None = None,
) -> tuple[httpx.Client, EmbeddingClient]:
    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport)
    embedding = EmbeddingClient(
        FAKE_KEY,
        "nvidia/nemotron-3-embed-1b",
        2,
        client=http,
        sleep=sleep if sleep is not None else _noop_sleep,
        monotonic=lambda: 10.0,
    )
    return http, embedding


@pytest.mark.parametrize("input_type", ["query", "passage"])
def test_embedding_request_uses_requested_input_type(input_type: EmbeddingInputType) -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(loads(request.content))
        return httpx.Response(200, json=_payload(1))

    http, embedding = _client(handler)
    try:
        vectors = embedding.embed_many(("synthetic policy text",), input_type=input_type)
    finally:
        embedding.close()
        http.close()

    assert seen[0]["input_type"] == input_type
    assert seen[0]["input"] == ["synthetic policy text"]
    assert len(vectors) == 1
    assert len(vectors[0]) == EMBEDDING_DIMENSIONS


def test_embedding_batches_eight_and_paces_the_next_request() -> None:
    request_sizes: list[int] = []
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        inputs = loads(request.content)["input"]
        request_sizes.append(len(inputs))
        return httpx.Response(200, json=_payload(len(inputs)))

    http, embedding = _client(handler, sleep=delays.append)
    try:
        results = embedding.embed_many(
            tuple(f"Synthetic passage {index}" for index in range(EMBEDDING_BATCH_SIZE + 1)),
            input_type="passage",
        )
    finally:
        embedding.close()
        http.close()

    assert request_sizes == [EMBEDDING_BATCH_SIZE, 1]
    assert delays == [EMBEDDING_PACING_SECONDS]
    assert len(results) == EMBEDDING_BATCH_SIZE + 1


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [(429, EmbeddingUnavailableError), (500, EmbeddingUnavailableError)],
)
def test_provider_errors_are_structured_and_do_not_expose_response_body(
    status_code: int, expected_error: type[Exception]
) -> None:
    http, embedding = _client(
        lambda _request: httpx.Response(status_code, text="synthetic-secret response body")
    )
    try:
        with pytest.raises(expected_error) as raised:
            embedding.embed_many(("synthetic text",), input_type="query")
    finally:
        embedding.close()
        http.close()

    assert "synthetic-secret" not in str(raised.value)


def test_wrong_vector_dimension_is_a_structured_invalid_response() -> None:
    http, embedding = _client(
        lambda _request: httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5]}]})
    )
    try:
        with pytest.raises(EmbeddingResponseInvalidError):
            embedding.embed_many(("synthetic text",), input_type="query")
    finally:
        embedding.close()
        http.close()


def test_connection_timeout_is_a_structured_unavailable_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("synthetic timeout")

    http, embedding = _client(handler)
    try:
        with pytest.raises(EmbeddingUnavailableError):
            embedding.embed_many(("synthetic text",), input_type="query")
    finally:
        embedding.close()
        http.close()
