"""Safe, typed failures from external service clients."""


class ProviderClientError(Exception):
    """Keep provider response details out of logs and customer-facing errors."""

    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.safe_message = message


class EmbeddingUnavailableError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "EMBEDDING_UNAVAILABLE",
            "The embedding service is temporarily unavailable.",
            retryable=True,
        )


class EmbeddingResponseInvalidError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "EMBEDDING_RESPONSE_INVALID",
            "The embedding service returned an invalid response.",
            retryable=False,
        )


class PaymentRequestInvalidError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "PAYMENT_REQUEST_INVALID", "The payment request was rejected.", retryable=False
        )


class PaymentIdempotencyConflictError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "PAYMENT_IDEMPOTENCY_CONFLICT",
            "The payment key conflicts with a prior request.",
            retryable=False,
        )


class PaymentRequestNotSentError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "PAYMENT_NOT_SENT", "The payment request could not be sent.", retryable=True
        )


class PaymentOutcomeUnknownError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "PAYMENT_OUTCOME_UNKNOWN",
            "The payment result is unknown; reconcile it before retrying.",
            retryable=False,
        )


class PaymentLookupNotFoundError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "PAYMENT_NOT_FOUND", "The payment operation was not found.", retryable=False
        )


class PaymentLookupUnavailableError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "PAYMENT_LOOKUP_UNAVAILABLE",
            "The payment lookup is temporarily unavailable.",
            retryable=True,
        )


class ShippingNotFoundError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "SHIPPING_NOT_FOUND", "The tracking record was not found.", retryable=False
        )


class ShippingUnavailableError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "SHIPPING_UNAVAILABLE",
            "Shipping information is temporarily unavailable.",
            retryable=True,
        )


class ShippingInvalidResponseError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "SHIPPING_RESPONSE_INVALID",
            "The shipping service returned an invalid response.",
            retryable=False,
        )


class ShippingInvalidRequestError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "SHIPPING_REQUEST_INVALID", "The tracking request is invalid.", retryable=False
        )


class TicketingNotFoundError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "TICKETING_NOT_FOUND", "The ticketing record was not found.", retryable=False
        )


class TicketingInvalidError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "TICKETING_INVALID", "The ticketing request was rejected.", retryable=False
        )


class TicketingUnavailableError(ProviderClientError):
    def __init__(self) -> None:
        super().__init__(
            "TICKETING_UNAVAILABLE",
            "The ticketing service is temporarily unavailable.",
            retryable=True,
        )
