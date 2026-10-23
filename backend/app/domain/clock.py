"""Injectable UTC clocks and Asia/Kolkata business-date helpers."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

STORE_TIME_ZONE = ZoneInfo("Asia/Kolkata")


class Clock(Protocol):
    """Provides the current UTC time without coupling domain logic to wall-clock time."""

    def now_utc(self) -> datetime: ...


class SystemClock:
    """Read the real current time as an aware UTC datetime."""

    def now_utc(self) -> datetime:
        return datetime.now(UTC)


@dataclass(frozen=True)
class FixedClock:
    """Provide one fixed aware UTC time for deterministic tests."""

    fixed_time: datetime

    def __post_init__(self) -> None:
        if self.fixed_time.tzinfo is None:
            raise ValueError("fixed_time must be timezone-aware")

    def now_utc(self) -> datetime:
        return self.fixed_time.astimezone(UTC)


def business_date_from_utc(utc_time: datetime) -> date:
    """Convert an aware UTC timestamp into the store's business date."""
    if utc_time.tzinfo is None:
        raise ValueError("utc_time must be timezone-aware")
    return utc_time.astimezone(STORE_TIME_ZONE).date()


def today_in_store_timezone(clock: Clock) -> date:
    """Read today's store business date through an injectable clock."""
    return business_date_from_utc(clock.now_utc())
