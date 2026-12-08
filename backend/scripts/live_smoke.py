"""Make one synthetic live call to each configured text provider."""

from __future__ import annotations

import argparse
import math
import os
import re
from collections.abc import Mapping
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr

from app.agents.llm_client import (
    LLMClient,
    LLMClientLimits,
    LLMProviderError,
    LLMResponseInvalidError,
    PerRunBudget,
    TokenPacer,
    _schema_name,
    _strict_schema,
    create_groq_transport,
)
from app.clients.embedding_client import EmbeddingClient
from scripts.provider_spike import GROQ_SYSTEM_PROMPT

SMOKE_OUTPUT_TOKENS = 32
SMOKE_TOKENS_PER_MINUTE = 8000
SMOKE_MAX_RETRY_AFTER_SECONDS = 30
VARIANT_OUTPUT_TOKENS = 256
VARIANT_USER_TEXT = "I need a refund for my synthetic order."
MAX_PROVIDER_ERROR_BYTES = 16 * 1024
_PROVIDER_PARAM_PATTERN = re.compile(r"[A-Za-z0-9_.\[\]-]{1,128}\Z")


class SmokeConfigurationError(Exception):
    """A required process environment setting is missing or invalid."""


class ComplaintClassification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    category: Literal["order_status", "refund_request", "damaged_item", "unclear"]


class _StatusTransport(httpx.BaseTransport):
    """Capture status and an allowlisted provider-error diagnosis."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self._inner = inner
        self.status_code: int | None = None
        self.provider_error_category: str | None = None
        self.provider_error_param: str | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        self.status_code = response.status_code
        if not response.is_success:
            category, param = _read_provider_error(response)
            self.provider_error_category = category
            self.provider_error_param = param
            headers = dict(response.headers)
            for header in ("content-length", "content-encoding", "transfer-encoding"):
                headers.pop(header, None)
            response.close()
            return httpx.Response(
                response.status_code,
                headers=headers,
                content=b"",
                request=request,
            )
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


def _read_provider_error(response: httpx.Response) -> tuple[str, str]:
    body = bytearray()
    truncated = False
    try:
        for chunk in response.iter_bytes():
            remaining = MAX_PROVIDER_ERROR_BYTES - len(body)
            body.extend(chunk[:remaining])
            if len(chunk) > remaining:
                truncated = True
                break
    except (httpx.HTTPError, ValueError):
        return "other", "none"
    if truncated:
        return "other", "none"

    try:
        payload = httpx.Response(200, content=bytes(body)).json()
    except (ValueError, UnicodeDecodeError):
        return "other", "none"
    if not isinstance(payload, dict):
        return "other", "none"
    raw_error = payload.get("error")
    if not isinstance(raw_error, dict):
        return "other", "none"

    raw_type = raw_error.get("type")
    raw_code = raw_error.get("code")
    raw_param = raw_error.get("param", payload.get("param"))
    error_type = raw_type.casefold() if isinstance(raw_type, str) else ""
    error_code = raw_code.casefold() if isinstance(raw_code, str) else ""
    param = _provider_param_name(raw_param)

    context_errors = {"context_length_exceeded", "context_too_long"}
    if error_type in context_errors or error_code in context_errors:
        category = "context_too_long"
    elif error_code in {"model_not_found", "model_decommissioned", "model_not_available"}:
        category = "model_unsupported"
    elif param == "model":
        category = "model_unsupported"
    elif error_code in {"json_validate_failed", "invalid_json_schema", "schema_rejected"}:
        category = "schema_rejected"
    elif param.startswith("response_format"):
        category = "schema_rejected"
    elif error_code in {"unsupported_parameter", "invalid_value", "bad_request"} or (
        param not in {"none", "unknown"}
    ):
        category = "param_invalid"
    else:
        category = "other"
    return category, param


def _provider_param_name(value: object) -> str:
    if not isinstance(value, str):
        return "none"
    known_params = {
        "model",
        "messages",
        "response_format",
        "reasoning_effort",
        "max_completion_tokens",
    }
    if value in known_params or (
        value.startswith("response_format.json_schema.")
        and _PROVIDER_PARAM_PATTERN.fullmatch(value)
    ):
        return value
    return "unknown"


def _write_result(
    step: str,
    succeeded: bool,
    error: Exception | None,
    transport: _StatusTransport | None,
    *,
    include_provider_error: bool = False,
) -> None:
    result = "success" if succeeded else "fail"
    exception_class = "none" if error is None else _exception_name(error)
    line = (
        f"step={step} result={result} exception_class={exception_class} "
        f"http_status={_status_code(transport, error)}"
    )
    if include_provider_error:
        category = transport.provider_error_category if transport else None
        param = transport.provider_error_param if transport else None
        line += f" provider_error_category={category or 'none'} param={param or 'none'}"
    print(line)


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
            max_output_tokens=VARIANT_OUTPUT_TOKENS,
            tokens_per_minute=SMOKE_TOKENS_PER_MINUTE,
            max_retry_after_seconds=SMOKE_MAX_RETRY_AFTER_SECONDS,
        )
        payload, output_limit = _variant_payload("e", model)
        client = LLMClient(
            model,
            api_key,
            limits,
            captured,
            PerRunBudget(1),
            TokenPacer(SMOKE_TOKENS_PER_MINUTE),
        )
        with client:
            completion, _ = client._request(payload, output_limit)
            content = completion.choices[0].message.content if completion.choices else None
            if content is None:
                raise LLMResponseInvalidError
            ComplaintClassification.model_validate_json(content)
        succeeded = True
    except Exception as caught:
        error = caught
    finally:
        if captured is not None and client is None:
            captured.close()
        _write_result(
            "llm_structured", succeeded, error, captured, include_provider_error=True
        )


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


def _variant_payload(variant: str, model: str) -> tuple[dict[str, object], int]:
    """Build one isolated request-shape probe without changing the app client."""
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    json_schema: dict[str, object] = {
        "name": "_smoke_output",
        "strict": True,
        "schema": schema,
    }
    payload: dict[str, object] = {
        "model": model,
        "messages": [{"role": "user", "content": "Return the small smoke schema."}],
        "max_completion_tokens": SMOKE_OUTPUT_TOKENS,
        "response_format": {
            "type": "json_schema",
            "json_schema": json_schema,
        },
    }
    output_limit = SMOKE_OUTPUT_TOKENS

    if variant == "a":
        json_schema["name"] = "smoke_output"
    elif variant == "b":
        payload.pop("max_completion_tokens")
    elif variant == "c":
        payload["reasoning_effort"] = "low"
    elif variant == "d":
        payload["messages"] = [
            {"role": "system", "content": GROQ_SYSTEM_PROMPT},
            {"role": "user", "content": VARIANT_USER_TEXT},
        ]
    elif variant == "e":
        output_limit = VARIANT_OUTPUT_TOKENS
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": GROQ_SYSTEM_PROMPT},
                {"role": "user", "content": VARIANT_USER_TEXT},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": _schema_name(ComplaintClassification),
                    "strict": True,
                    "schema": _strict_schema(
                        ComplaintClassification.model_json_schema()
                    ),
                },
            },
            "reasoning_effort": "low",
            "max_completion_tokens": VARIANT_OUTPUT_TOKENS,
        }
    elif variant == "f":
        json_schema["strict"] = False
    else:
        raise ValueError("unknown request variant")
    return payload, output_limit


def _run_variant(
    variant: str,
    environ: Mapping[str, str],
    transport: httpx.BaseTransport | None,
) -> None:
    captured: _StatusTransport | None = None
    client: LLMClient | None = None
    error: Exception | None = None
    try:
        api_key = SecretStr(_required(environ, "GROQ_API_KEY"))
        model = _required(environ, "LLM_MODEL")
        timeout_seconds = _timeout(environ)
        payload, output_limit = _variant_payload(variant, model)
        captured = _StatusTransport(transport or create_groq_transport())
        limits = LLMClientLimits(
            timeout_seconds=timeout_seconds,
            max_model_calls_per_run=1,
            max_retries=0,
            max_output_tokens=max(SMOKE_OUTPUT_TOKENS, output_limit),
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
            client._request(payload, output_limit)
    except Exception as caught:
        error = caught
    finally:
        if captured is not None and client is None:
            captured.close()
        print(f"variant={variant} http_status={_status_code(captured, error)}")


def run_live_smoke(
    environ: Mapping[str, str] | None = None,
    *,
    groq_transport: httpx.BaseTransport | None = None,
    embedding_transport: httpx.BaseTransport | None = None,
    variant: str | None = None,
) -> None:
    """Run the standard smoke, or exactly one selected LLM request variant."""
    selected_environ = os.environ if environ is None else environ
    if variant is not None:
        if variant not in {"a", "b", "c", "d", "e", "f"}:
            raise ValueError("variant must be one of a, b, c, d, e, f")
        _run_variant(variant, selected_environ, groq_transport)
        return
    _run_llm(selected_environ, groq_transport)
    _run_embedding(selected_environ, embedding_transport)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("a", "b", "c", "d", "e", "f"))
    args = parser.parse_args()
    run_live_smoke(variant=args.variant)


if __name__ == "__main__":
    main()
