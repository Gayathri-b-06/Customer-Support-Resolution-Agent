"""Synthetic order tracking endpoint."""

import asyncio
import json
from pathlib import Path
from typing import cast

from fastapi import APIRouter, Request

from ..errors import MockServiceError
from ..state import MockState
from .schemas import ShippingResponse

FIXTURES_PATH = Path(__file__).with_name("fixtures.json")


def build_shipping_router() -> APIRouter:
    router = APIRouter(prefix="/shipping", tags=["shipping"])

    @router.get("/orders/{display_id}", response_model=ShippingResponse)
    async def get_shipping_order(display_id: str, request: Request) -> ShippingResponse:
        state: MockState = request.app.state.mock_state
        async with state.lock:
            behavior = state.shipping_next
            state.shipping_next = type(behavior)()
        if behavior.name == "unavailable":
            raise MockServiceError(
                503, "SHIPPING_UNAVAILABLE", "Shipping information is temporarily unavailable."
            )
        if behavior.delay_seconds:
            await asyncio.sleep(behavior.delay_seconds)

        fixture = next(
            (row for row in _fixtures() if row["order_reference"] == display_id), None
        )
        if fixture is None:
            raise MockServiceError(404, "NOT_FOUND", "The requested resource was not found.")
        return ShippingResponse(
            order_reference=display_id,
            status=cast(str, fixture["status"]),  # type: ignore[arg-type]
            carrier="Synthetic Parcel",
            tracking_reference=f"MOCK-{display_id}",
        )

    return router


def _fixtures() -> list[dict[str, object]]:
    data = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
    rows = data.get("orders") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise RuntimeError("shipping fixtures are invalid")
    return cast(list[dict[str, object]], rows)
