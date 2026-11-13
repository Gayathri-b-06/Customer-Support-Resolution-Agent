"""Bounded, paced NVIDIA embedding calls with secret-safe typed failures."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Sequence
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr, StrictFloat, StrictInt, ValidationError

from app.clients.errors import EmbeddingResponseInvalidError, EmbeddingUnavailableError

NVIDIA_EMBEDDING_URL = "https://integrate.api.nvidia.com/v1/embeddings"
EMBEDDING_DIMENSIONS = 2048
EMBEDDING_BATCH_SIZE = 8
EMBEDDING_PACING_SECONDS = 3.0
MAX_EMBEDDING_RESPONSE_BYTES = 1024 * 1024
EmbeddingInputType = Literal["query", "passage"]
EmbeddingVector = tuple[float, ...]


class EmbeddingProvider(Protocol):
    model: str

    def embed_many(
        self, texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[EmbeddingVector, ...]: ...


class _EmbeddingDatum(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    index: StrictInt
    embedding: list[StrictFloat]


class _EmbeddingResponse(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    data: list[_EmbeddingDatum]


class EmbeddingClient:
    """Call the approved NVIDIA model in bounded batches and pace request starts."""

    def __init__(
        self,
        api_key: SecretStr,
        model: str,
        timeout_seconds: float,
        *,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if not model or timeout_seconds <= 0:
            raise ValueError("An embedding model and positive timeout are required")
        self._api_key = api_key
        self.model = model
        self.timeout = httpx.Timeout(timeout_seconds)
        self.sleep = sleep
        self.monotonic = monotonic
        self._last_request_started: float | None = None
        self._owns_client = client is None
        self.client = client or httpx.Client(
            timeout=self.timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    def embed_many(
        self, texts: Sequence[str], *, input_type: EmbeddingInputType
    ) -> tuple[EmbeddingVector, ...]:
        """Embed texts in batches, preserving input order and checking vector dimensions."""
        if any(not isinstance(value, str) or not value.strip() for value in texts):
            raise ValueError("Embedding inputs must be non-empty text")

        all_vectors: list[EmbeddingVector] = []
        for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            batch = tuple(texts[start : start + EMBEDDING_BATCH_SIZE])
            all_vectors.extend(self._embed_batch(batch, input_type=input_type))
        return tuple(all_vectors)

    def _embed_batch(
        self, texts: tuple[str, ...], *, input_type: EmbeddingInputType
    ) -> tuple[EmbeddingVector, ...]:
        self._pace_request_start()
        try:
            with self.client.stream(
                "POST",
                NVIDIA_EMBEDDING_URL,
                headers={
                    "Authorization": f"Bearer {self._api_key.get_secret_value()}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "input": list(texts),
                    "input_type": input_type,
                    "encoding_format": "float",
                    "truncate": "NONE",
                },
                timeout=self.timeout,
            ) as response:
                if not response.is_success:
                    raise EmbeddingUnavailableError
                length_header = response.headers.get("content-length")
                if length_header is not None and int(length_header) > MAX_EMBEDDING_RESPONSE_BYTES:
                    raise EmbeddingResponseInvalidError
                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > MAX_EMBEDDING_RESPONSE_BYTES:
                        raise EmbeddingResponseInvalidError
                    body.extend(chunk)
        except (httpx.HTTPError, ValueError, OverflowError):
            raise EmbeddingUnavailableError from None

        try:
            parsed = _EmbeddingResponse.model_validate_json(bytes(body))
        except (ValidationError, ValueError, json.JSONDecodeError):
            raise EmbeddingResponseInvalidError from None

        data = sorted(parsed.data, key=lambda item: item.index)
        if len(data) != len(texts) or [item.index for item in data] != list(range(len(texts))):
            raise EmbeddingResponseInvalidError
        vectors = tuple(tuple(item.embedding) for item in data)
        if any(
            len(vector) != EMBEDDING_DIMENSIONS
            or not all(math.isfinite(value) for value in vector)
            for vector in vectors
        ):
            raise EmbeddingResponseInvalidError
        return vectors

    def _pace_request_start(self) -> None:
        now = self.monotonic()
        if self._last_request_started is not None:
            remaining = EMBEDDING_PACING_SECONDS - (now - self._last_request_started)
            if remaining > 0:
                self.sleep(remaining)
        self._last_request_started = self.monotonic()

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> EmbeddingClient:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()
