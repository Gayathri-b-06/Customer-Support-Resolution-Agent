"""Tests for deterministic Asia/Kolkata business dates."""

from datetime import UTC, datetime

import pytest

from app.domain.clock import FixedClock, business_date_from_utc, today_in_store_timezone


def test_business_date_can_be_the_next_day_in_kolkata() -> None:
    utc_time = datetime(2026, 10, 23, 20, 0, tzinfo=UTC)

    assert business_date_from_utc(utc_time).isoformat() == "2026-10-24"
    assert today_in_store_timezone(FixedClock(utc_time)).isoformat() == "2026-10-24"


def test_fixed_clock_normalizes_an_aware_time_to_utc() -> None:
    fixed_clock = FixedClock(datetime(2026, 10, 24, 1, 30, tzinfo=UTC))

    assert fixed_clock.now_utc().tzinfo is UTC


@pytest.mark.parametrize("value", [datetime(2026, 10, 23, 20, 0), datetime(2026, 10, 23, 0, 0)])
def test_clock_helpers_reject_naive_times(value: datetime) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        business_date_from_utc(value)
    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock(value)
