"""Per-process in-memory state for the synthetic mock services."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Literal

PaymentBehaviorName = Literal[
    "normal", "delay", "fail", "timeout_after_accept", "accept_pending"
]
ShippingBehaviorName = Literal["normal", "unavailable", "delay"]
TicketingBehaviorName = Literal["normal", "fail", "delay"]


@dataclass(frozen=True)
class NextBehavior:
    name: str = "normal"
    delay_seconds: float = 0.0


@dataclass(frozen=True)
class RefundPayload:
    order_reference: str
    return_reference: str
    amount_minor: int
    currency: str


@dataclass
class RefundOperation:
    provider_reference: str
    payload: RefundPayload
    status: str
    confirm_on_lookup: bool = False


@dataclass(frozen=True)
class TicketRecord:
    display_id: str
    status: str
    note: str | None


@dataclass
class MockState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    payment_by_key: dict[str, RefundOperation] = field(default_factory=dict)
    payment_key_by_reference: dict[str, str] = field(default_factory=dict)
    payment_next: NextBehavior = field(default_factory=NextBehavior)
    shipping_next: NextBehavior = field(default_factory=NextBehavior)
    ticketing_next: NextBehavior = field(default_factory=NextBehavior)
    tickets: dict[str, TicketRecord] = field(default_factory=dict)

    def reset(self) -> None:
        self.payment_by_key.clear()
        self.payment_key_by_reference.clear()
        self.payment_next = NextBehavior()
        self.shipping_next = NextBehavior()
        self.ticketing_next = NextBehavior()
        self.tickets.clear()
