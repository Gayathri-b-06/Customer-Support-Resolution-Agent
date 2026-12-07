"""Mocked-provider tests for the owner-run live smoke command."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest

from app.clients.embedding_client import EMBEDDING_DIMENSIONS
from scripts.live_smoke import run_live_smoke

_ENVIRON = {
    "GROQ_API_KEY": "synthetic-groq-key",
    "LLM_MODEL": "synthetic-groq-model",
    "NVIDIA_API_KEY": "synthetic-nvidia-key",
    "EMBEDDING_MODEL": "synthetic-embedding-model",
    "PROVIDER_TIMEOUT_SECONDS": "2",
}


def _llm_success(request: httpx.Request) -> httpx.Response:
    assert request.headers["authorization"] == "Bearer synthetic-groq-key"
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": '{"ok":true}'}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
        headers={
            "x-ratelimit-remaining-requests": "10",
            "x-ratelimit-remaining-tokens": "7000",
        },
    )


def _embedding_success(request: httpx.Request) -> httpx.Response:
    assert request.headers["authorization"] == "Bearer synthetic-nvidia-key"
    return httpx.Response(
        200,
        json={
            "data": [{"index": 0, "embedding": [0.25] * EMBEDDING_DIMENSIONS}]
        },
    )


def _transport(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def test_live_smoke_success_makes_one_call_each_and_prints_only_summary(
    capsys: pytest.CaptureFixture[str],
) -> None:
    llm_requests: list[httpx.Request] = []
    embedding_requests: list[httpx.Request] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        llm_requests.append(request)
        return _llm_success(request)

    def embedding_handler(request: httpx.Request) -> httpx.Response:
        embedding_requests.append(request)
        return _embedding_success(request)

    run_live_smoke(
        _ENVIRON,
        groq_transport=_transport(llm_handler),
        embedding_transport=_transport(embedding_handler),
    )

    output = capsys.readouterr()
    assert output.out.splitlines() == [
        "step=llm_structured result=success exception_class=none http_status=200",
        "step=embedding result=success exception_class=none http_status=200",
    ]
    assert output.err == ""
    assert len(llm_requests) == 1
    assert len(embedding_requests) == 1
    llm_payload = json.loads(llm_requests[0].content)
    embedding_payload = json.loads(embedding_requests[0].content)
    assert llm_payload["model"] == "synthetic-groq-model"
    assert llm_payload["max_completion_tokens"] == 32
    assert embedding_payload["model"] == "synthetic-embedding-model"
    assert embedding_payload["input"] == ["Synthetic provider smoke input."]


def test_live_smoke_provider_failures_print_only_class_and_http_status(
    capsys: pytest.CaptureFixture[str],
) -> None:
    llm_requests: list[httpx.Request] = []
    embedding_requests: list[httpx.Request] = []

    def failed_llm(request: httpx.Request) -> httpx.Response:
        llm_requests.append(request)
        return httpx.Response(503, text="raw provider response with synthetic key")

    def failed_embedding(request: httpx.Request) -> httpx.Response:
        embedding_requests.append(request)
        return httpx.Response(410, text="private response body https://synthetic.invalid")

    run_live_smoke(
        _ENVIRON,
        groq_transport=_transport(failed_llm),
        embedding_transport=_transport(failed_embedding),
    )

    output = capsys.readouterr()
    assert output.out.splitlines() == [
        "step=llm_structured result=fail exception_class=LLMProviderError http_status=503",
        "step=embedding result=fail exception_class=EmbeddingUnavailableError http_status=410",
    ]
    assert output.err == ""
    assert len(llm_requests) == 1
    assert len(embedding_requests) == 1
    assert "synthetic key" not in output.out
    assert "private response body" not in output.out
    assert "synthetic.invalid" not in output.out
    assert "Bearer" not in output.out


def test_invalid_structured_output_cannot_send_a_repair_request(
    capsys: pytest.CaptureFixture[str],
) -> None:
    llm_requests: list[httpx.Request] = []

    def invalid_llm(request: httpx.Request) -> httpx.Response:
        llm_requests.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "not the requested schema"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
            },
            headers={
                "x-ratelimit-remaining-requests": "10",
                "x-ratelimit-remaining-tokens": "7000",
            },
        )

    run_live_smoke(
        _ENVIRON,
        groq_transport=_transport(invalid_llm),
        embedding_transport=_transport(_embedding_success),
    )

    output = capsys.readouterr()
    assert output.out.splitlines() == [
        "step=llm_structured result=fail exception_class=StructuredOutputError http_status=200",
        "step=embedding result=success exception_class=none http_status=200",
    ]
    assert len(llm_requests) == 1


def test_live_smoke_missing_configuration_does_not_print_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    environment = dict(_ENVIRON)
    environment.pop("GROQ_API_KEY")
    llm_transport = _transport(lambda _request: httpx.Response(200))
    embedding_transport = _transport(_embedding_success)

    run_live_smoke(
        environment,
        groq_transport=llm_transport,
        embedding_transport=embedding_transport,
    )

    output = capsys.readouterr()
    assert output.out.splitlines() == [
        "step=llm_structured result=fail exception_class=SmokeConfigurationError http_status=none",
        "step=embedding result=success exception_class=none http_status=200",
    ]
