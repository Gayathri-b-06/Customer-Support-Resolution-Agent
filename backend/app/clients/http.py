"""Shared bounded HTTP behavior for provider clients."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from time import sleep as system_sleep
from urllib.parse import urljoin, urlsplit

import httpx

MAX_RETRIES = 3
MAX_RESPONSE_BODY_BYTES = 64 * 1024
INITIAL_RETRY_DELAY_SECONDS = 0.05
MAX_RETRY_DELAY_SECONDS = 0.2
_READ_CHUNK_BYTES = 8192


class ResponseTooLargeError(ValueError):
    """Raised when a provider response exceeds the in-memory parsing bound."""


def bounded_retry_count(max_retries: int) -> int:
    if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
        raise ValueError("max_retries must be a non-negative integer")
    return min(max_retries, MAX_RETRIES)


def retry_delay(retry_number: int) -> float:
    delay: float = INITIAL_RETRY_DELAY_SECONDS * float(2**retry_number)
    return min(delay, MAX_RETRY_DELAY_SECONDS)


def resolve_base_url(base_url: str) -> str:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Provider base URL must contain only an HTTP(S) origin and path")
    return base_url.rstrip("/") + "/"


def health_url(base_url: str) -> str:
    parsed = urlsplit(resolve_base_url(base_url))
    hostname = parsed.hostname
    if hostname is None:
        raise ValueError("Provider base URL must include a host")
    rendered_host = f"[{hostname}]" if ":" in hostname else hostname
    authority = rendered_host if parsed.port is None else f"{rendered_host}:{parsed.port}"
    return f"{parsed.scheme}://{authority}/health"


class BoundedHttpClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        *,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = system_sleep,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.base_url = resolve_base_url(base_url)
        self.timeout = httpx.Timeout(timeout_seconds)
        self.sleep = sleep
        self._owns_client = client is None
        self.client = client or httpx.Client(
            timeout=self.timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    def read_response(
        self,
        method: str,
        path: str,
        *,
        headers: Mapping[str, str] | None = None,
        json_body: object | None = None,
    ) -> tuple[int, bytes]:
        url = urljoin(self.base_url, path)
        with self.client.stream(
            method,
            url,
            headers=headers,
            json=json_body,
            timeout=self.timeout,
        ) as response:
            content_length = response.headers.get("content-length")
            if content_length is not None:
                try:
                    declared_length = int(content_length)
                except ValueError:
                    declared_length = 0
                if declared_length > MAX_RESPONSE_BODY_BYTES:
                    raise ResponseTooLargeError
            body = bytearray()
            for chunk in response.iter_bytes(chunk_size=_READ_CHUNK_BYTES):
                if len(body) + len(chunk) > MAX_RESPONSE_BODY_BYTES:
                    raise ResponseTooLargeError
                body.extend(chunk)
            return response.status_code, bytes(body)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> BoundedHttpClient:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()
