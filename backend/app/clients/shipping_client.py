"""Typed, bounded calls to the synthetic shipping provider."""

from __future__ import annotations

import re
from collections.abc import Callable
from json import JSONDecodeError
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from app.clients.errors import (
    ShippingInvalidRequestError,
    ShippingInvalidResponseError,
    ShippingNotFoundError,
    ShippingUnavailableError,
)
from app.clients.http import (
    BoundedHttpClient,
    ResponseTooLargeError,
    bounded_retry_count,
    retry_delay,
)
from app.clients.models import TrackingResult

_DISPLAY_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,64}$")


class ShippingClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        max_retries: int,
        *,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._http = BoundedHttpClient(
            base_url,
            timeout_seconds,
            client=client,
            transport=transport,
            **({} if sleep is None else {"sleep": sleep}),
        )
        self._max_retries = bounded_retry_count(max_retries)

    def get_tracking(self, display_id: str) -> TrackingResult:
        if not isinstance(display_id, str) or not _DISPLAY_ID_PATTERN.fullmatch(display_id):
            raise ShippingInvalidRequestError
        path = f"orders/{quote(display_id, safe='')}"
        for attempt in range(self._max_retries + 1):
            try:
                status_code, body = self._http.read_response("GET", path)
            except (httpx.HTTPError, ResponseTooLargeError):
                if self._wait_or_exhaust(attempt):
                    continue
                raise ShippingUnavailableError from None

            if status_code == 404:
                raise ShippingNotFoundError
            if status_code in {408, 429} or status_code >= 500:
                if self._wait_or_exhaust(attempt):
                    continue
                raise ShippingUnavailableError
            if not 200 <= status_code < 300:
                raise ShippingInvalidResponseError
            try:
                result = TrackingResult.model_validate_json(body)
            except (ValidationError, JSONDecodeError):
                if self._wait_or_exhaust(attempt):
                    continue
                raise ShippingUnavailableError from None
            if result.order_reference != display_id:
                if self._wait_or_exhaust(attempt):
                    continue
                raise ShippingUnavailableError
            return result
        raise ShippingUnavailableError

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> ShippingClient:
        self._http.__enter__()
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    def _wait_or_exhaust(self, attempt: int) -> bool:
        if attempt >= self._max_retries:
            return False
        self._http.sleep(retry_delay(attempt))
        return True
