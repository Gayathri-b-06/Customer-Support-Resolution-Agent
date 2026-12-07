"""Make one synthetic live call to each configured text provider."""

from __future__ import annotations

import math
import os
from collections.abc import Mapping

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr

from app.agents.llm_client import (
    LLMClient,
    LLMClientLimits,
    LLMProviderError,
    PerRunBudget,
    TokenPacer,
    create_groq_transport,
)
from app.clients.embedding_client import EmbeddingClient

SMOKE_OUTPUT_TOKENS = 32
SMOKE_TOKENS_PER_MINUTE = 8000
SMOKE_MAX_RETRY_AFTER_SECONDS = 30


class SmokeConfigurationError(Exception):
    """A required process environment setting is missing or invalid."""


class _SmokeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ok: bool


class _StatusTransport(httpx.BaseTransport):
    """Remember only the numeric HTTP status while delegating the request."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self._inner = inner
        self.status_code: int | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        self.status_code = response.status_code
        return response

    def close(self) -> None:
        self._inner.close()


def _required(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name)
    if value is None or not value.strip():
        raise SmokeConfigurationError
    return value


def _timeout(environ: Mapping[str, str]) -> float:
    try:
        value = float(_required(environ, "PROVIDER_TIMEOUT_SECONDS"))
    except (SmokeConfigurationError, ValueError, OverflowError):
        raise SmokeConfigurationError from None
    if not math.isfinite(value) or value <= 0:
        raise SmokeConfigurationError
    return value


def _exception_name(error: Exception) -> str:
    name = type(error).__name__
    return name if name.isascii() and name.isidentifier() else "UnknownException"


def _status_code(transport: _StatusTransport | None, error: Exception | None) -> str:
    status = transport.status_code if transport is not None else None
    if status is None and isinstance(error, LLMProviderError):
        status = error.status_code
    return str(status) if isinstance(status, int) and 100 <= status <= 599 else "none"


def _write_result(
    step: str,
    succeeded: bool,
    error: Exception | None,
    transport: _StatusTransport | None,
) -> None:
    result = "success" if succeeded else "fail"
    exception_class = "none" if error is None else _exception_name(error)
    print(
        f"step={step} result={result} exception_class={exception_class} "
        f"http_status={_status_code(transport, error)}"
    )


def _run_llm(
    environ: Mapping[str, str], transport: httpx.BaseTransport | None
) -> None:
    captured: _StatusTransport | None = None
    client: LLMClient | None = None
    error: Exception | None = None
    succeeded = False
    try:
        api_key = SecretStr(_required(environ, "GROQ_API_KEY"))
        model = _required(environ, "LLM_MODEL")
        timeout_seconds = _timeout(environ)
        captured = _StatusTransport(transport or create_groq_transport())
        limits = LLMClientLimits(
            timeout_seconds=timeout_seconds,
            max_model_calls_per_run=1,
            max_retries=0,
            max_output_tokens=SMOKE_OUTPUT_TOKENS,
            tokens_per_minute=SMOKE_TOKENS_PER_MINUTE,
            max_retry_after_seconds=SMOKE_MAX_RETRY_AFTER_SECONDS,
        )
        client = LLMClient(
            model,
            api_key,
            limits,
            captured,
            PerRunBudget(1),
            TokenPacer(SMOKE_TOKENS_PER_MINUTE),
        )
        with client:
            client.complete_structured(
                ({"role": "user", "content": "Return the small smoke schema."},),
                _SmokeOutput,
                max_output_tokens=SMOKE_OUTPUT_TOKENS,
            )
        succeeded = True
    except Exception as caught:
        error = caught
    finally:
        if captured is not None and client is None:
            captured.close()
        _write_result("llm_structured", succeeded, error, captured)


def _run_embedding(
    environ: Mapping[str, str], transport: httpx.BaseTransport | None
) -> None:
    captured: _StatusTransport | None = None
    client: EmbeddingClient | None = None
    error: Exception | None = None
    succeeded = False
    try:
        api_key = SecretStr(_required(environ, "NVIDIA_API_KEY"))
        model = _required(environ, "EMBEDDING_MODEL")
        timeout_seconds = _timeout(environ)
        captured = _StatusTransport(
            transport if transport is not None else httpx.HTTPTransport(trust_env=False)
        )
        client = EmbeddingClient(
            api_key,
            model,
            timeout_seconds,
            transport=captured,
        )
        with client:
            client.embed_many(("Synthetic provider smoke input.",), input_type="passage")
        succeeded = True
    except Exception as caught:
        error = caught
    finally:
        if captured is not None and client is None:
            captured.close()
        _write_result("embedding", succeeded, error, captured)


def run_live_smoke(
    environ: Mapping[str, str] | None = None,
    *,
    groq_transport: httpx.BaseTransport | None = None,
    embedding_transport: httpx.BaseTransport | None = None,
) -> None:
    """Run exactly one structured LLM request and one embedding request."""
    selected_environ = os.environ if environ is None else environ
    _run_llm(selected_environ, groq_transport)
    _run_embedding(selected_environ, embedding_transport)


def main() -> None:
    run_live_smoke()


if __name__ == "__main__":
    main()
