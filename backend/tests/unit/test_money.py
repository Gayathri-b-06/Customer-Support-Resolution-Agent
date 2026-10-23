"""Tests for integer-paise money helpers."""

import pytest

from app.domain.money import add_paise, format_inr_paise, require_positive_amount, subtract_paise


@pytest.mark.parametrize("amount", [0, -1, 1.5, True])
def test_require_positive_amount_rejects_invalid_values(amount: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        require_positive_amount(amount)  # type: ignore[arg-type]


def test_add_paise_adds_positive_integer_amounts() -> None:
    assert add_paise(249900, 100) == 250000


def test_subtract_paise_allows_a_zero_result() -> None:
    assert subtract_paise(249900, 249900) == 0


def test_subtract_paise_rejects_a_negative_result() -> None:
    with pytest.raises(ValueError, match="negative"):
        subtract_paise(100, 101)


@pytest.mark.parametrize(
    ("amount_paise", "expected"),
    [
        (249900, "₹2,499"),
        (12500000, "₹1,25,000"),
        (249950, "₹2,499.50"),
    ],
)
def test_format_inr_paise_uses_indian_grouping(amount_paise: int, expected: str) -> None:
    assert format_inr_paise(amount_paise) == expected
