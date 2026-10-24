"""Integer-paise helpers for deterministic INR amounts."""


def require_positive_amount(amount_paise: int) -> int:
    """Return a positive paise amount or reject non-integer and non-positive values."""
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int):
        raise TypeError("amount_paise must be an integer")
    if amount_paise <= 0:
        raise ValueError("amount_paise must be positive")
    return amount_paise


def require_non_negative_amount(amount_paise: int) -> int:
    """Return a non-negative paise amount or reject invalid values."""
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int):
        raise TypeError("amount_paise must be an integer")
    if amount_paise < 0:
        raise ValueError("amount_paise must be non-negative")
    return amount_paise


def add_paise(first_amount_paise: int, second_amount_paise: int) -> int:
    """Add two validated non-negative paise amounts."""
    first_amount = require_non_negative_amount(first_amount_paise)
    second_amount = require_non_negative_amount(second_amount_paise)
    return first_amount + second_amount


def subtract_paise(amount_paise: int, amount_to_subtract_paise: int) -> int:
    """Subtract a non-negative amount without allowing a negative balance."""
    remaining_amount_paise = (
        require_non_negative_amount(amount_paise)
        - require_non_negative_amount(amount_to_subtract_paise)
    )
    if remaining_amount_paise < 0:
        raise ValueError("subtraction cannot produce a negative paise amount")
    return remaining_amount_paise


def format_inr_paise(amount_paise: int) -> str:
    """Format a non-negative paise amount with Indian grouping and optional decimals."""
    validated_amount_paise = require_non_negative_amount(amount_paise)
    rupees, paise = divmod(validated_amount_paise, 100)
    rendered_rupees = _format_indian_integer(rupees)
    if paise == 0:
        return f"₹{rendered_rupees}"
    return f"₹{rendered_rupees}.{paise:02d}"


def _format_indian_integer(value: int) -> str:
    digits = str(value)
    if len(digits) <= 3:
        return digits

    final_group = digits[-3:]
    remaining_digits = digits[:-3]
    groups: list[str] = []
    while remaining_digits:
        groups.append(remaining_digits[-2:])
        remaining_digits = remaining_digits[:-2]
    return ",".join(reversed(groups)) + f",{final_group}"
