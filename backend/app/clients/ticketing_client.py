"""Typed, bounded calls to the synthetic ticketing provider."""

from __future__ import annotations

import re
from collections.abc import Callable
from json import JSONDecodeError
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from app.clients.errors import (
    TicketingInvalidError,
    TicketingNotFoundError,
    TicketingUnavailableError,
)
from app.clients.http import (
    BoundedHttpClient,
    ResponseTooLargeError,
    bounded_retry_count,
    retry_delay,
)
from app.clients.models import TicketResult
from app.domain.enums import TicketStatus

_DISPLAY_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_MAX_NOTE_CHARACTERS = 4000


class TicketingClient:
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

    def update_ticket_status(
        self, display_id: str, status: TicketStatus, note: str | None = None
    ) -> TicketResult:
        path = self._ticket_path(display_id)
        if not isinstance(status, TicketStatus):
            raise TicketingInvalidError
        self._validate_note(note)
        return self._request_with_retries(
            "PUT", path, display_id, json_body={"status": status.value, "note": note}
        )

    def get_ticket(self, display_id: str) -> TicketResult:
        return self._request_with_retries("GET", self._ticket_path(display_id), display_id)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> TicketingClient:
        self._http.__enter__()
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    @staticmethod
    def _ticket_path(display_id: str) -> str:
        if not isinstance(display_id, str) or not _DISPLAY_ID_PATTERN.fullmatch(display_id):
            raise TicketingInvalidError
        return f"tickets/{quote(display_id, safe='')}"

    @staticmethod
    def _validate_note(note: str | None) -> None:
        if note is not None and (
            not isinstance(note, str) or len(note) > _MAX_NOTE_CHARACTERS or "\x00" in note
        ):
            raise TicketingInvalidError

    def _request_with_retries(
        self,
        method: str,
        path: str,
        display_id: str,
        *,
        json_body: object | None = None,
    ) -> TicketResult:
        for attempt in range(self._max_retries + 1):
            try:
                status_code, body = self._http.read_response(
                    method, path, json_body=json_body
                )
            except (httpx.HTTPError, ResponseTooLargeError):
                if self._wait_or_exhaust(attempt):
                    continue
                raise TicketingUnavailableError from None

            if status_code == 404:
                raise TicketingNotFoundError
            if status_code in {400, 422}:
                # I stop on validation errors because repeating the same invalid update cannot help.
                raise TicketingInvalidError
            if status_code in {408, 429} or status_code >= 500:
                if self._wait_or_exhaust(attempt):
                    continue
                raise TicketingUnavailableError
            if not 200 <= status_code < 300:
                raise TicketingInvalidError
            try:
                result = TicketResult.model_validate_json(body)
            except (ValidationError, JSONDecodeError):
                if self._wait_or_exhaust(attempt):
                    continue
                raise TicketingUnavailableError from None
            if result.display_id != display_id:
                if self._wait_or_exhaust(attempt):
                    continue
                raise TicketingUnavailableError
            return result
        raise TicketingUnavailableError

    def _wait_or_exhaust(self, attempt: int) -> bool:
        if attempt >= self._max_retries:
            return False
        self._http.sleep(retry_delay(attempt))
        return True
