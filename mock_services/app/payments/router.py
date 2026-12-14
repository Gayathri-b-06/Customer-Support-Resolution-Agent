"""Idempotent refund operation endpoints for the local payment mock."""

import asyncio
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, Request

from ..errors import MockServiceError
from ..state import MockState, RefundOperation, RefundPayload
from .schemas import RefundOperationResponse, RefundRequest

IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9._:-]{1,128}$"
IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=IDEMPOTENCY_KEY_PATTERN,
    ),
]


def build_payments_router() -> APIRouter:
    router = APIRouter(prefix="/payments", tags=["payments"])

    @router.post("/refunds", response_model=RefundOperationResponse)
    async def create_refund(
        body: RefundRequest, request: Request, idempotency_key: IdempotencyKey
    ) -> RefundOperationResponse:
        state: MockState = request.app.state.mock_state
        payload = RefundPayload(
            body.order_reference,
            body.return_reference,
            body.amount_minor,
            body.currency,
        )

        # I consume the fault only after FastAPI has validated the complete request.
        async with state.lock:
            behavior = state.payment_next
            state.payment_next = type(behavior)()
            operation = state.payment_by_key.get(idempotency_key)
            if operation is not None:
                if operation.payload != payload:
                    raise MockServiceError(
                        409,
                        "IDEMPOTENCY_KEY_REUSED",
                        "The idempotency key was already used with different refund details.",
                    )
            else:
                if behavior.name == "fail":
                    status = "rejected"
                elif behavior.name in {"accept_pending", "timeout_after_accept"}:
                    status = "accepted"
                else:
                    status = "confirmed"
                operation = RefundOperation(
                    provider_reference=f"mock_refund_{uuid4().hex}",
                    payload=payload,
                    status=status,
                    confirm_on_lookup=behavior.name
                    in {"accept_pending", "timeout_after_accept"},
                )
                # I confirm these accepted operations on their first provider lookup.
                state.payment_by_key[idempotency_key] = operation
                state.payment_key_by_reference[operation.provider_reference] = idempotency_key

            response = _response(operation)
            delay_seconds = (
                behavior.delay_seconds
                if behavior.name in {"delay", "timeout_after_accept"}
                else 0.0
            )

        # The lock protects only key comparison and creation; no caller waits while holding it.
        if delay_seconds:
            await asyncio.sleep(delay_seconds)
        return response

    @router.get("/refunds/by-key/{idempotency_key}", response_model=RefundOperationResponse)
    async def get_refund_by_key(
        idempotency_key: str, request: Request
    ) -> RefundOperationResponse:
        state: MockState = request.app.state.mock_state
        async with state.lock:
            operation = state.payment_by_key.get(idempotency_key)
            if operation is None:
                raise _not_found()
            _confirm_on_first_lookup(operation)
            return _response(operation)

    @router.get(
        "/refunds/by-reference/{provider_reference}", response_model=RefundOperationResponse
    )
    async def get_refund_by_reference(
        provider_reference: str, request: Request
    ) -> RefundOperationResponse:
        state: MockState = request.app.state.mock_state
        async with state.lock:
            idempotency_key = state.payment_key_by_reference.get(provider_reference)
            if idempotency_key is None:
                raise _not_found()
            operation = state.payment_by_key[idempotency_key]
            _confirm_on_first_lookup(operation)
            return _response(operation)

    return router


def _confirm_on_first_lookup(operation: RefundOperation) -> None:
    if operation.confirm_on_lookup:
        operation.status = "confirmed"
        operation.confirm_on_lookup = False


def _response(operation: RefundOperation) -> RefundOperationResponse:
    return RefundOperationResponse(
        provider_reference=operation.provider_reference,
        order_reference=operation.payload.order_reference,
        return_reference=operation.payload.return_reference,
        amount_minor=operation.payload.amount_minor,
        currency="INR",
        status=operation.status,  # type: ignore[arg-type]
    )


def _not_found() -> MockServiceError:
    return MockServiceError(404, "NOT_FOUND", "The requested resource was not found.")
