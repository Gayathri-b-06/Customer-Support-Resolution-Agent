"""Shared validation for customer-written message text."""

from typing import Annotated

from pydantic import BeforeValidator, StringConstraints

MAX_CUSTOMER_MESSAGE_LENGTH = 4000


def normalize_customer_message(value: object) -> str:
    """Trim customer text and reject invalid content before it reaches the database."""
    if not isinstance(value, str):
        raise ValueError("message must be text")
    if "\x00" in value:
        raise ValueError("message contains an unsupported character")
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("message must not be blank")
    if len(trimmed) > MAX_CUSTOMER_MESSAGE_LENGTH:
        raise ValueError("message is too long")
    return trimmed


CustomerMessageBody = Annotated[
    str,
    BeforeValidator(normalize_customer_message),
    StringConstraints(min_length=1, max_length=MAX_CUSTOMER_MESSAGE_LENGTH),
]
