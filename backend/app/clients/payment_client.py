"""Typed, bounded calls to the mock payment provider."""

from __future__ import annotations

import re
from collections.abc import Callable
from json import JSONDecodeError
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from app.clients.errors import (
    PaymentIdempotencyConflictError,
    PaymentLookupNotFoundError,
    PaymentLookupUnavailableError,
    PaymentOutcomeUnknownError,
    PaymentRequestInvalidError,
    PaymentRequestNotSentError,
)
from app.clients.http import (
    BoundedHttpClient,
    ResponseTooLargeError,
    bounded_retry_count,
    health_url,
    retry_delay,
)
from app.clients.models import RefundProviderResponse, RefundResult
from app.domain.money import require_positive_amount

IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_REFERENCE_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_PROVIDER_REFERENCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class PaymentClient:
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

    def create_refund(
        self,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> RefundResult:
        """Send one refund request; an uncertain result must be reconciled, never replayed here."""
        payload = self._validated_payload(
            idempotency_key, order_reference, return_reference, amount_minor, currency
        )
        try:
            status_code, body = self._http.read_response(
                "POST",
                "refunds",
                headers={"Idempotency-Key": idempotency_key},
                json_body=payload,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            raise PaymentRequestNotSentError from error
        except (httpx.HTTPError, ResponseTooLargeError) as error:
            raise PaymentOutcomeUnknownError from error

        if status_code in {400, 422}:
            raise PaymentRequestInvalidError
        if status_code == 409:
            raise PaymentIdempotencyConflictError
        if not 200 <= status_code < 300:
            # A 404, other 4xx, redirect, or 5xx cannot prove whether the provider acted.
            raise PaymentOutcomeUnknownError
        try:
            provider_result = RefundProviderResponse.model_validate_json(body)
        except (ValidationError, JSONDecodeError) as error:
            raise PaymentOutcomeUnknownError from error
        if (
            provider_result.amount_minor != amount_minor
            or provider_result.currency != currency
            or provider_result.order_reference != order_reference
            or provider_result.return_reference != return_reference
        ):
            raise PaymentOutcomeUnknownError
        return RefundResult(
            provider_reference=provider_result.provider_reference,
            status=provider_result.status,
            amount_minor=provider_result.amount_minor,
            currency=provider_result.currency,
        )

    def get_refund_by_key(self, idempotency_key: str) -> RefundResult:
        self._validate_idempotency_key(idempotency_key)
        return self._lookup(f"refunds/by-key/{quote(idempotency_key, safe='')}")

    def get_refund_by_reference(self, provider_reference: str) -> RefundResult:
        if not isinstance(provider_reference, str) or not _PROVIDER_REFERENCE_PATTERN.fullmatch(
            provider_reference
        ):
            raise PaymentRequestInvalidError
        return self._lookup(f"refunds/by-reference/{quote(provider_reference, safe='')}")

    def ping(self) -> bool:
        """Check the provider root health route without sending a payment key."""
        try:
            status_code, _body = self._http.read_response(
                "GET", health_url(self._http.base_url)
            )
        except httpx.HTTPError:
            return False
        return status_code == 200

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> PaymentClient:
        self._http.__enter__()
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    def _lookup(self, path: str) -> RefundResult:
        for attempt in range(self._max_retries + 1):
            try:
                status_code, body = self._http.read_response("GET", path)
            except (httpx.HTTPError, ResponseTooLargeError, ValidationError, JSONDecodeError):
                if self._wait_or_exhaust(attempt):
                    continue
                raise PaymentLookupUnavailableError from None

            if status_code == 404:
                raise PaymentLookupNotFoundError
            if status_code in {408, 429} or status_code >= 500:
                if self._wait_or_exhaust(attempt):
                    continue
                raise PaymentLookupUnavailableError
            if not 200 <= status_code < 300:
                raise PaymentRequestInvalidError
            try:
                return RefundResult.model_validate_json(body)
            except (ValidationError, JSONDecodeError):
                if self._wait_or_exhaust(attempt):
                    continue
                raise PaymentLookupUnavailableError from None
        raise PaymentLookupUnavailableError

    def _wait_or_exhaust(self, attempt: int) -> bool:
        if attempt >= self._max_retries:
            return False
        self._http.sleep(retry_delay(attempt))
        return True

    @classmethod
    def _validated_payload(
        cls,
        idempotency_key: str,
        order_reference: str,
        return_reference: str,
        amount_minor: int,
        currency: str,
    ) -> dict[str, str | int]:
        cls._validate_idempotency_key(idempotency_key)
        if not isinstance(order_reference, str) or not _REFERENCE_PATTERN.fullmatch(
            order_reference
        ):
            raise PaymentRequestInvalidError
        if not isinstance(return_reference, str) or not _REFERENCE_PATTERN.fullmatch(
            return_reference
        ):
            raise PaymentRequestInvalidError
        try:
            require_positive_amount(amount_minor)
        except (TypeError, ValueError) as error:
            raise PaymentRequestInvalidError from error
        if currency != "INR":
            raise PaymentRequestInvalidError
        return {
            "order_reference": order_reference,
            "return_reference": return_reference,
            "amount_minor": amount_minor,
            "currency": currency,
        }

    @staticmethod
    def _validate_idempotency_key(idempotency_key: str) -> None:
        if not isinstance(idempotency_key, str) or not IDEMPOTENCY_KEY_PATTERN.fullmatch(
            idempotency_key
        ):
            raise PaymentRequestInvalidError
