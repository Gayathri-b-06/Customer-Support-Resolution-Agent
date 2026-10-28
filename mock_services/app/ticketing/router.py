"""Idempotent ticket status and note updates for the local ticketing mock."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import StringConstraints

from ..errors import MockServiceError
from ..state import MockState, TicketRecord
from .schemas import TicketResponse, TicketUpdateRequest

TicketReference = Annotated[str, StringConstraints(min_length=1, max_length=64)]


def build_ticketing_router() -> APIRouter:
    router = APIRouter(prefix="/ticketing", tags=["ticketing"])

    @router.put("/tickets/{display_id}", response_model=TicketResponse)
    async def update_ticket(
        display_id: TicketReference, body: TicketUpdateRequest, request: Request
    ) -> TicketResponse:
        state: MockState = request.app.state.mock_state
        async with state.lock:
            behavior = state.ticketing_next
            state.ticketing_next = type(behavior)()
            if behavior.name == "fail":
                raise MockServiceError(
                    500, "TICKETING_FAILURE", "The ticketing service failed."
                )
            record = TicketRecord(display_id, body.status, body.note)
            state.tickets[display_id] = record
        if behavior.delay_seconds:
            await asyncio.sleep(behavior.delay_seconds)
        return _response(record)

    @router.get("/tickets/{display_id}", response_model=TicketResponse)
    async def get_ticket(display_id: str, request: Request) -> TicketResponse:
        state: MockState = request.app.state.mock_state
        async with state.lock:
            record = state.tickets.get(display_id)
        if record is None:
            raise MockServiceError(404, "NOT_FOUND", "The requested resource was not found.")
        return _response(record)

    return router


def _response(record: TicketRecord) -> TicketResponse:
    return TicketResponse(
        display_id=record.display_id,
        status=record.status,
        note=record.note,
    )
