"""Mocked-provider tests for the owner-run live smoke command."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest

from app.clients.embedding_client import EMBEDDING_DIMENSIONS
from scripts.live_smoke import run_live_smoke
from scripts.provider_spike import GROQ_SYSTEM_PROMPT, _json_mode

_ENVIRON = {
    "GROQ_API_KEY": "synthetic-groq-key",
    "LLM_MODEL": "synthetic-groq-model",
    "NVIDIA_API_KEY": "synthetic-nvidia-key",
    "EMBEDDING_MODEL": "synthetic-embedding-model",
    "PROVIDER_TIMEOUT_SECONDS": "2",
}
_VARIANT_USER_TEXT = "I need a refund for my synthetic order."


def _llm_success(request: httpx.Request) -> httpx.Response:
    assert request.headers["authorization"] == "Bearer synthetic-groq-key"
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": '{"category":"refund_request"}'}}],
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
        "step=llm_structured result=success exception_class=none http_status=200 "
        "provider_error_category=none param=none",
        "step=embedding result=success exception_class=none http_status=200",
    ]
    assert output.err == ""
    assert len(llm_requests) == 1
    assert len(embedding_requests) == 1
    llm_payload = json.loads(llm_requests[0].content)
    embedding_payload = json.loads(embedding_requests[0].content)
    assert llm_payload["model"] == "synthetic-groq-model"
    assert llm_payload == {
        "model": "synthetic-groq-model",
        "messages": [
            {"role": "system", "content": GROQ_SYSTEM_PROMPT},
            {"role": "user", "content": _VARIANT_USER_TEXT},
        ],
        "response_format": _json_mode(True)["response_format"],
        "reasoning_effort": "low",
        "max_completion_tokens": 256,
    }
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
        "step=llm_structured result=fail exception_class=LLMProviderError http_status=503 "
        "provider_error_category=other param=none",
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
        "step=llm_structured result=fail exception_class=ValidationError http_status=200 "
        "provider_error_category=none param=none",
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
        "step=llm_structured result=fail exception_class=SmokeConfigurationError http_status=none "
        "provider_error_category=none param=none",
        "step=embedding result=success exception_class=none http_status=200",
    ]


@pytest.mark.parametrize(
    ("error_fields", "expected_category", "expected_param"),
    [
        (
            {
                "type": "invalid_request_error",
                "code": "json_validate_failed",
                "param": "response_format",
            },
            "schema_rejected",
            "response_format",
        ),
        (
            {
                "type": "invalid_request_error",
                "code": "model_not_found",
                "param": "model",
            },
            "model_unsupported",
            "model",
        ),
        (
            {
                "type": "invalid_request_error",
                "code": "unsupported_parameter",
                "param": "max_completion_tokens",
            },
            "param_invalid",
            "max_completion_tokens",
        ),
        (
            {
                "type": "context_length_exceeded",
                "code": "context_length_exceeded",
                "param": "messages",
            },
            "context_too_long",
            "messages",
        ),
        (
            {
                "type": "unexpected_provider_type",
                "code": "unrecognized-provider-code",
                "param": "synthetic secret text",
            },
            "other",
            "unknown",
        ),
    ],
)
def test_live_smoke_maps_provider_error_to_safe_category(
    capsys: pytest.CaptureFixture[str],
    error_fields: dict[str, str],
    expected_category: str,
    expected_param: str,
) -> None:
    private_message = "private provider message with synthetic key https://secret.invalid"

    def failed_llm(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {**error_fields, "message": private_message}},
        )

    run_live_smoke(
        _ENVIRON,
        groq_transport=_transport(failed_llm),
        embedding_transport=_transport(_embedding_success),
    )

    output = capsys.readouterr()
    assert output.out.splitlines() == [
        "step=llm_structured result=fail exception_class=LLMProviderError http_status=400 "
        f"provider_error_category={expected_category} param={expected_param}",
        "step=embedding result=success exception_class=none http_status=200",
    ]
    assert output.err == ""
    assert private_message not in output.out
    assert "unrecognized-provider-code" not in output.out
    assert "synthetic secret text" not in output.out
    assert "Bearer" not in output.out


@pytest.mark.parametrize(
    ("variant", "expected_change"),
    [
        ("a", "name"),
        ("b", "no_max_tokens"),
        ("c", "reasoning"),
        ("d", "messages"),
        ("f", "non_strict"),
    ],
)
def test_live_smoke_variant_sends_one_request_with_only_requested_change(
    capsys: pytest.CaptureFixture[str],
    variant: str,
    expected_change: str,
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _llm_success(request)

    run_live_smoke(
        _ENVIRON,
        groq_transport=_transport(handler),
        variant=variant,
    )

    output = capsys.readouterr()
    assert output.out == f"variant={variant} http_status=200\n"
    assert output.err == ""
    assert len(requests) == 1
    payload = json.loads(requests[0].content)
    response_format = payload["response_format"]
    schema_info = response_format["json_schema"]
    if expected_change == "name":
        assert schema_info["name"] == "smoke_output"
    else:
        assert schema_info["name"] == "_smoke_output"
    if expected_change == "no_max_tokens":
        assert "max_completion_tokens" not in payload
    else:
        assert payload["max_completion_tokens"] == 32
    assert payload.get("reasoning_effort") == (
        "low" if expected_change == "reasoning" else None
    )
    if expected_change == "messages":
        assert payload["messages"] == [
            {"role": "system", "content": GROQ_SYSTEM_PROMPT},
            {"role": "user", "content": _VARIANT_USER_TEXT},
        ]
    else:
        assert payload["messages"] == [
            {"role": "user", "content": "Return the small smoke schema."}
        ]
    assert schema_info["strict"] is (expected_change != "non_strict")


def test_live_smoke_variant_e_matches_p2_0_schema_and_request_shape(
    capsys: pytest.CaptureFixture[str],
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _llm_success(request)

    run_live_smoke(
        _ENVIRON,
        groq_transport=_transport(handler),
        variant="e",
    )

    output = capsys.readouterr()
    assert output.out == "variant=e http_status=200\n"
    assert output.err == ""
    assert len(requests) == 1
    payload = json.loads(requests[0].content)
    assert payload == {
        "model": "synthetic-groq-model",
        "messages": [
            {"role": "system", "content": GROQ_SYSTEM_PROMPT},
            {"role": "user", "content": _VARIANT_USER_TEXT},
        ],
        "response_format": _json_mode(True)["response_format"],
        "reasoning_effort": "low",
        "max_completion_tokens": 256,
    }


def test_live_smoke_variant_prints_only_status_for_provider_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            400,
            json={
                "error": {
                    "message": "secret response text",
                    "param": "private-param",
                }
            },
        )

    run_live_smoke(
        _ENVIRON,
        groq_transport=_transport(handler),
        variant="c",
    )

    output = capsys.readouterr()
    assert output.out == "variant=c http_status=400\n"
    assert output.err == ""
    assert len(requests) == 1
    assert "secret response" not in output.out
    assert "private-param" not in output.out
