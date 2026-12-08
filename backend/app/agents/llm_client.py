"""Bounded Groq chat calls with typed results and secret-safe usage logs."""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Literal, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_LLM_RESPONSE_BYTES = 1024 * 1024
MAX_LLM_RETRIES = 3
MAX_MODEL_CALLS_PER_RUN = 8
TOKEN_ESTIMATE_CHARS_PER_TOKEN = 4
TOKEN_WINDOW_SECONDS = 60.0
logger = logging.getLogger(__name__)

ModelT = TypeVar("ModelT", bound=BaseModel)


def create_groq_transport() -> httpx.BaseTransport:
    """Build the only outbound HTTP transport needed by the approved Groq client."""
    return httpx.HTTPTransport(trust_env=False)


class LLMClientError(Exception):
    """A sanitized, typed model-call failure."""

    code = "LLM_UNAVAILABLE"
    retryable = False

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code.replace("_", " ").capitalize())


class LLMRunCallLimitError(LLMClientError):
    code = "LLM_RUN_CALL_LIMIT"


class LLMPerMinuteLimitError(LLMClientError):
    code = "LLM_PER_MINUTE_LIMIT"
    retryable = True


class LLMDailyLimitError(LLMClientError):
    code = "LLM_DAILY_LIMIT"
    retryable = True


class LLMRetryAfterTooLongError(LLMClientError):
    code = "LLM_RETRY_AFTER_TOO_LONG"

    def __init__(self, limit_kind: Literal["minute", "daily"]) -> None:
        self.limit_kind = limit_kind
        super().__init__()


class LLMTimeoutError(LLMClientError):
    code = "LLM_TIMEOUT"
    retryable = False


class LLMProviderError(LLMClientError):
    code = "LLM_PROVIDER_ERROR"

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__()


class LLMResponseInvalidError(LLMClientError):
    code = "LLM_RESPONSE_INVALID"


class StructuredOutputError(LLMClientError):
    """A sanitized structured-output failure with a stable reason code."""

    code = "LLM_STRUCTURED_OUTPUT_ERROR"

    def __init__(
        self,
        reason_code: Literal[
            "repair_invalid_output", "repair_budget_exhausted", "repair_call_failed"
        ],
        *,
        cause_code: str | None = None,
    ) -> None:
        self.reason_code = reason_code
        self.cause_code = cause_code
        super().__init__()


class LLMStructuredOutputInvalidError(StructuredOutputError):
    code = "LLM_STRUCTURED_OUTPUT_INVALID"

    def __init__(self, reason_code: Literal["repair_invalid_output"]) -> None:
        super().__init__(reason_code)


class _StructuredValidationFailure(Exception):
    def __init__(self, summary: tuple[str, ...]) -> None:
        self.summary = summary


class LLMToolOutputInvalidError(LLMClientError):
    code = "LLM_TOOL_OUTPUT_INVALID"


@dataclass(frozen=True)
class LLMClientLimits:
    """Configured bounds copied from Settings by the application composition point."""

    timeout_seconds: float
    max_model_calls_per_run: int
    max_retries: int
    max_output_tokens: int
    tokens_per_minute: int
    max_retry_after_seconds: float

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.max_model_calls_per_run < 1:
            raise ValueError("max_model_calls_per_run must be positive")
        if not 0 <= self.max_retries <= MAX_LLM_RETRIES:
            raise ValueError(f"max_retries must be between 0 and {MAX_LLM_RETRIES}")
        if not 1 <= self.max_output_tokens <= 2000:
            raise ValueError("max_output_tokens must be between 1 and 2000")
        if not 0 < self.tokens_per_minute <= 8000 or self.max_retry_after_seconds <= 0:
            raise ValueError("token and retry-after limits must be positive")

    @property
    def effective_max_model_calls_per_run(self) -> int:
        return min(self.max_model_calls_per_run, MAX_MODEL_CALLS_PER_RUN)


class PerRunBudget:
    """Counts provider attempts for one run; construct a fresh instance per ticket run."""

    def __init__(self, max_model_calls: int) -> None:
        if max_model_calls < 1:
            raise ValueError("max_model_calls must be positive")
        # Keep the owner-approved hard ceiling even if an old setting is higher.
        self.max_model_calls = min(max_model_calls, MAX_MODEL_CALLS_PER_RUN)
        self.calls_used = 0
        self._lock = threading.Lock()

    def reserve_call(self) -> None:
        """Count a request before sending it, including each 429 retry attempt."""
        with self._lock:
            if self.calls_used >= self.max_model_calls:
                raise LLMRunCallLimitError
            self.calls_used += 1


@dataclass
class _TokenReservation:
    started_at: float
    tokens: int


class TokenPacer:
    """A process-shared TPM pacer; per-run call counts remain in PerRunBudget."""

    def __init__(
        self,
        tokens_per_minute: int,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if tokens_per_minute <= 0:
            raise ValueError("tokens_per_minute must be positive")
        self.tokens_per_minute = tokens_per_minute
        self.sleep = sleep
        self.monotonic = monotonic
        self._reservations: deque[_TokenReservation] = deque()
        self._daily_requests_remaining: int | None = None
        self._lock = threading.Lock()

    def reserve(self, tokens: int, deadline: float) -> _TokenReservation:
        if tokens > self.tokens_per_minute:
            raise LLMPerMinuteLimitError
        while True:
            now = self.monotonic()
            remaining_time = deadline - now
            if remaining_time <= 0:
                raise LLMTimeoutError
            with self._lock:
                self._discard_expired(now)
                if self._daily_requests_remaining == 0:
                    raise LLMDailyLimitError
                reserved = sum(item.tokens for item in self._reservations)
                if reserved + tokens <= self.tokens_per_minute:
                    reservation = _TokenReservation(now, tokens)
                    self._reservations.append(reservation)
                    return reservation
                delay = max(0.0, self._reservations[0].started_at + TOKEN_WINDOW_SECONDS - now)
            if delay >= remaining_time:
                self.sleep(remaining_time)
                raise LLMTimeoutError
            self.sleep(delay)

    def release(self, reservation: _TokenReservation) -> None:
        with self._lock:
            try:
                self._reservations.remove(reservation)
            except ValueError:
                return

    def reconcile(self, reservation: _TokenReservation, actual_tokens: int) -> None:
        with self._lock:
            reservation.tokens = actual_tokens

    def observe_headers(self, headers: Mapping[str, str]) -> tuple[int | None, int | None]:
        remaining_requests = _optional_nonnegative_int(
            headers.get("x-ratelimit-remaining-requests")
        )
        remaining_tokens = _optional_nonnegative_int(
            headers.get("x-ratelimit-remaining-tokens")
        )
        if remaining_requests is not None:
            with self._lock:
                self._daily_requests_remaining = remaining_requests
        return remaining_requests, remaining_tokens

    def _discard_expired(self, now: float) -> None:
        while self._reservations and now - self._reservations[0].started_at >= TOKEN_WINDOW_SECONDS:
            self._reservations.popleft()


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost: Literal["not priced (free tier)"] = "not priced (free tier)"


@dataclass(frozen=True)
class StructuredResult[ModelT: BaseModel]:
    value: ModelT
    usage: LLMUsage


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    arguments_model: type[BaseModel]

    def __post_init__(self) -> None:
        if not self.name or not self.description:
            raise ValueError("tool name and description are required")


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: BaseModel


@dataclass(frozen=True)
class ToolCallResult:
    calls: tuple[ToolCall, ...]
    usage: LLMUsage


class _UsageData(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    prompt_tokens: int = Field(ge=0, strict=True)
    completion_tokens: int = Field(ge=0, strict=True)
    total_tokens: int = Field(ge=0, strict=True)


class _ToolFunctionData(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    name: str
    arguments: str


class _ToolCallData(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    id: str
    function: _ToolFunctionData


class _MessageData(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    content: str | None = None
    tool_calls: list[_ToolCallData] | None = None


class _ChoiceData(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    message: _MessageData


class _CompletionData(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    choices: list[_ChoiceData]
    usage: _UsageData


class LLMClient:
    """Groq Chat Completions adapter; it has no settings, DB, or service imports."""

    def __init__(
        self,
        model: str,
        api_key: SecretStr,
        limits: LLMClientLimits,
        transport: httpx.BaseTransport,
        run_budget: PerRunBudget,
        token_pacer: TokenPacer,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not model:
            raise ValueError("model is required")
        if run_budget.max_model_calls != limits.effective_max_model_calls_per_run:
            raise ValueError("run budget must match the configured call limit")
        if token_pacer.tokens_per_minute != limits.tokens_per_minute:
            raise ValueError("token pacer must match the configured per-minute limit")
        self.model = model
        self._api_key = api_key
        self.limits = limits
        self.run_budget = run_budget
        self.token_pacer = token_pacer
        self.sleep = sleep
        self.monotonic = monotonic
        self.wall_clock = wall_clock
        self._client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(limits.timeout_seconds),
            follow_redirects=False,
            trust_env=False,
        )

    def complete_structured(
        self,
        messages: Sequence[Mapping[str, object]],
        output_model: type[ModelT],
        *,
        max_output_tokens: int | None = None,
    ) -> StructuredResult[ModelT]:
        """Request strict JSON schema output, then validate it into the supplied model."""
        output_limit = self._output_limit(max_output_tokens)
        schema = _strict_schema(output_model.model_json_schema())
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [dict(message) for message in messages],
            "max_completion_tokens": output_limit,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": _schema_name(output_model),
                    "strict": True,
                    "schema": schema,
                },
            },
        }
        completion, usage = self._request(payload, output_limit)
        content = completion.choices[0].message.content if completion.choices else None
        try:
            value = _validate_structured_content(content, output_model)
        except _StructuredValidationFailure as invalid_first_output:
            repair_payload = dict(payload)
            repair_payload["messages"] = [
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "validation_error_summary": invalid_first_output.summary,
                            "schema": schema,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                }
            ]
            try:
                repair_completion, repair_usage = self._request(repair_payload, output_limit)
            except LLMRunCallLimitError:
                raise StructuredOutputError("repair_budget_exhausted") from None
            except LLMClientError as error:
                raise StructuredOutputError(
                    "repair_call_failed", cause_code=error.code
                ) from None
            repair_content = (
                repair_completion.choices[0].message.content
                if repair_completion.choices
                else None
            )
            try:
                value = _validate_structured_content(repair_content, output_model)
            except _StructuredValidationFailure:
                raise LLMStructuredOutputInvalidError("repair_invalid_output") from None
            usage = _combined_usage(usage, repair_usage)
        return StructuredResult(value=value, usage=usage)

    def call_tools(
        self,
        messages: Sequence[Mapping[str, object]],
        tools: Sequence[ToolDefinition],
        *,
        max_output_tokens: int | None = None,
        allow_no_tool_calls: bool = False,
    ) -> ToolCallResult:
        """Request tool calls as a separate request type from strict JSON output."""
        if not tools:
            raise ValueError("at least one tool is required")
        output_limit = self._output_limit(max_output_tokens)
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [dict(message) for message in messages],
            "max_completion_tokens": output_limit,
            "tools": [_tool_schema(tool) for tool in tools],
            "tool_choice": "auto",
        }
        completion, usage = self._request(payload, output_limit)
        if not completion.choices:
            raise LLMToolOutputInvalidError
        raw_calls = completion.choices[0].message.tool_calls or []
        definitions = {tool.name: tool for tool in tools}
        calls: list[ToolCall] = []
        for raw_call in raw_calls:
            definition = definitions.get(raw_call.function.name)
            if definition is None:
                raise LLMToolOutputInvalidError
            try:
                arguments = definition.arguments_model.model_validate_json(
                    raw_call.function.arguments
                )
            except (ValidationError, ValueError):
                raise LLMToolOutputInvalidError from None
            calls.append(
                ToolCall(
                    call_id=raw_call.id,
                    name=raw_call.function.name,
                    arguments=arguments,
                )
            )
        if not calls and not allow_no_tool_calls:
            raise LLMToolOutputInvalidError
        return ToolCallResult(calls=tuple(calls), usage=usage)

    def _output_limit(self, requested: int | None) -> int:
        if requested is None:
            return self.limits.max_output_tokens
        if not 1 <= requested <= self.limits.max_output_tokens:
            raise ValueError("max_output_tokens exceeds the configured limit")
        return requested

    def _request(
        self, payload: dict[str, object], output_limit: int
    ) -> tuple[_CompletionData, LLMUsage]:
        deadline = self.monotonic() + self.limits.timeout_seconds
        estimated_tokens = _estimate_request_tokens(payload, output_limit)
        for attempt in range(self.limits.max_retries + 1):
            reservation = self.token_pacer.reserve(estimated_tokens, deadline)
            remaining_seconds = deadline - self.monotonic()
            if remaining_seconds <= 0:
                self.token_pacer.release(reservation)
                raise LLMTimeoutError
            try:
                self.run_budget.reserve_call()
            except LLMRunCallLimitError:
                self.token_pacer.release(reservation)
                raise
            try:
                with self._client.stream(
                    "POST",
                    GROQ_CHAT_COMPLETIONS_URL,
                    headers={
                        "Authorization": f"Bearer {self._api_key.get_secret_value()}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=httpx.Timeout(remaining_seconds),
                ) as response:
                    remaining_requests, remaining_tokens = self.token_pacer.observe_headers(
                        response.headers
                    )
                    if response.status_code == 429:
                        retry_after = _retry_after_seconds(
                            response.headers.get("retry-after"), self.wall_clock()
                        )
                        self.token_pacer.release(reservation)
                        if remaining_requests == 0:
                            raise LLMDailyLimitError
                        if retry_after is None:
                            raise LLMPerMinuteLimitError
                        if retry_after > self.limits.max_retry_after_seconds:
                            raise LLMRetryAfterTooLongError("minute")
                        if attempt >= self.limits.max_retries:
                            raise LLMPerMinuteLimitError
                        remaining_seconds = deadline - self.monotonic()
                        if retry_after >= remaining_seconds:
                            self.sleep(max(0.0, remaining_seconds))
                            raise LLMTimeoutError
                        self.sleep(retry_after)
                        continue
                    if not response.is_success:
                        raise LLMProviderError(response.status_code)
                    body = _read_bounded_body(response)
            except httpx.TimeoutException:
                raise LLMTimeoutError from None
            except httpx.HTTPError:
                raise LLMProviderError(0) from None

            try:
                completion = _CompletionData.model_validate_json(body)
            except (ValidationError, ValueError):
                raise LLMResponseInvalidError from None
            if not completion.choices:
                raise LLMResponseInvalidError
            provider_usage = completion.usage
            if provider_usage.total_tokens != (
                provider_usage.prompt_tokens + provider_usage.completion_tokens
            ):
                raise LLMResponseInvalidError
            if provider_usage.completion_tokens > output_limit:
                raise LLMResponseInvalidError
            usage = LLMUsage(
                input_tokens=provider_usage.prompt_tokens,
                output_tokens=provider_usage.completion_tokens,
                total_tokens=provider_usage.total_tokens,
            )
            self.token_pacer.reconcile(reservation, usage.total_tokens)
            logger.info(
                "LLM token usage input=%d output=%d total=%d",
                usage.input_tokens,
                usage.output_tokens,
                usage.total_tokens,
            )
            return completion, usage
        raise LLMPerMinuteLimitError

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()


def _estimate_request_tokens(payload: Mapping[str, object], output_limit: int) -> int:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    estimated_input = math.ceil(len(encoded) / TOKEN_ESTIMATE_CHARS_PER_TOKEN)
    return estimated_input + output_limit


def _validate_structured_content[ModelT: BaseModel](
    content: str | None, output_model: type[ModelT]
) -> ModelT:
    if content is None:
        raise _StructuredValidationFailure(("$: missing_output",))
    try:
        return output_model.model_validate_json(content)
    except ValidationError as error:
        summary = tuple(
            f"{'.'.join(str(part) for part in item['loc']) or '$'}: {item['type']}"
            for item in error.errors(include_input=False)
        )
        raise _StructuredValidationFailure(summary or ("$: invalid_output",)) from None
    except ValueError:
        raise _StructuredValidationFailure(("$: invalid_json",)) from None


def _combined_usage(first: LLMUsage, second: LLMUsage) -> LLMUsage:
    input_tokens = first.input_tokens + second.input_tokens
    output_tokens = first.output_tokens + second.output_tokens
    return LLMUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
    )


def _strict_schema(schema: dict[str, object]) -> dict[str, object]:
    """Inline local refs and normalize a Pydantic schema for Groq strict mode."""
    return _normalize_strict_schema(schema, schema, ())


def _normalize_strict_schema(
    schema: dict[str, object],
    root_schema: dict[str, object],
    ref_stack: tuple[str, ...],
) -> dict[str, object]:
    reference = schema.get("$ref")
    if isinstance(reference, str):
        if reference in ref_stack:
            raise ValueError("Recursive JSON Schema references cannot be inlined")
        target = _resolve_schema_ref(reference, root_schema)
        merged = dict(target)
        merged.update({key: value for key, value in schema.items() if key != "$ref"})
        return _normalize_strict_schema(merged, root_schema, (*ref_stack, reference))

    result: dict[str, object] = {}
    for key, value in schema.items():
        if key in {"$defs", "$ref", "title", "default"}:
            continue
        if key == "properties" and isinstance(value, dict):
            result[key] = {
                name: _normalize_strict_schema(child, root_schema, ref_stack)
                if isinstance(child, dict)
                else child
                for name, child in value.items()
            }
        elif isinstance(value, dict):
            result[key] = _normalize_strict_schema(value, root_schema, ref_stack)
        elif isinstance(value, list):
            result[key] = [
                _normalize_strict_schema(child, root_schema, ref_stack)
                if isinstance(child, dict)
                else child
                for child in value
            ]
        else:
            result[key] = value

    properties = result.get("properties")
    if isinstance(properties, dict) or result.get("type") == "object":
        result["required"] = list(properties) if isinstance(properties, dict) else []
        result["additionalProperties"] = False
    return result


def _resolve_schema_ref(reference: str, root_schema: dict[str, object]) -> dict[str, object]:
    if reference == "#":
        return root_schema
    if not reference.startswith("#/"):
        raise ValueError("Only local JSON Schema references can be inlined")

    current: object = root_schema
    for token in reference[2:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            current = current.get(key)
        elif isinstance(current, list):
            try:
                current = current[int(key)]
            except (ValueError, IndexError):
                raise ValueError("Unresolvable JSON Schema reference") from None
        else:
            raise ValueError("Unresolvable JSON Schema reference")
        if current is None:
            raise ValueError("Unresolvable JSON Schema reference")
    if not isinstance(current, dict):
        raise ValueError("JSON Schema reference must resolve to an object")
    return current


def _schema_name(model: type[BaseModel]) -> str:
    raw_name = model.__name__.strip("_-")
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw_name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    name = "".join(
        character if character.isalnum() or character in "_-" else "_"
        for character in name
    ).strip("_-").lower()
    name = name[:64].rstrip("_-")
    return name if name and name[0].isalnum() else "schema_output"


def _tool_schema(tool: ToolDefinition) -> dict[str, object]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": _strict_schema(tool.arguments_model.model_json_schema()),
        },
    }


def _optional_nonnegative_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _retry_after_seconds(value: str | None, now: datetime) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        seconds = (retry_at - now).total_seconds()
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def _read_bounded_body(response: httpx.Response) -> bytes:
    content_length = response.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_LLM_RESPONSE_BYTES:
                raise LLMResponseInvalidError
        except ValueError:
            raise LLMResponseInvalidError from None
    body = bytearray()
    try:
        for chunk in response.iter_bytes():
            if len(body) + len(chunk) > MAX_LLM_RESPONSE_BYTES:
                raise LLMResponseInvalidError
            body.extend(chunk)
    except httpx.HTTPError:
        raise LLMProviderError(response.status_code) from None
    return bytes(body)
