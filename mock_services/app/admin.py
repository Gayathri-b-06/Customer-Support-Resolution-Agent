"""Loopback-only controls for deterministic, one-shot mock behavior."""

from ipaddress import ip_address
from typing import Literal, cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from .errors import MockServiceError
from .state import MockState, NextBehavior

MAX_DELAY_SECONDS = 30.0


class BehaviorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    behavior: Literal[
        "normal", "delay", "fail", "timeout_after_accept", "accept_pending", "unavailable"
    ]
    delay_seconds: float | None = Field(
        default=None,
        ge=0,
        le=MAX_DELAY_SECONDS,
        description=(
            "Use only with behavior 'delay' or 'timeout_after_accept'. "
            "Omit this field for all other behaviors."
        ),
    )


def require_loopback(request: Request) -> None:
    client = request.client
    try:
        is_local = client is not None and ip_address(client.host).is_loopback
    except ValueError:
        is_local = False
    if not is_local:
        raise MockServiceError(
            403,
            "LOCAL_ONLY",
            "Mock admin controls are available only from this machine.",
        )


def build_admin_router() -> APIRouter:
    router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_loopback)])

    @router.post("/reset")
    async def reset_state(request: Request) -> dict[str, str]:
        state = _state(request)
        async with state.lock:
            state.reset()
        return {"status": "reset"}

    @router.put("/payments/next-behavior")
    async def set_payment_behavior(
        body: BehaviorRequest, request: Request
    ) -> dict[str, str | float]:
        allowed = {"normal", "delay", "fail", "timeout_after_accept", "accept_pending"}
        if body.behavior not in allowed:
            raise MockServiceError(422, "INVALID_REQUEST", "The request is invalid.")
        behavior = _validated_behavior(body)
        state = _state(request)
        async with state.lock:
            state.payment_next = behavior
        return _behavior_response("payments", behavior)

    @router.put("/shipping/next-behavior")
    async def set_shipping_behavior(
        body: BehaviorRequest, request: Request
    ) -> dict[str, str | float]:
        if body.behavior not in {"normal", "delay", "unavailable"}:
            raise MockServiceError(422, "INVALID_REQUEST", "The request is invalid.")
        behavior = _validated_behavior(body)
        state = _state(request)
        async with state.lock:
            state.shipping_next = behavior
        return _behavior_response("shipping", behavior)

    @router.put("/ticketing/next-behavior")
    async def set_ticketing_behavior(
        body: BehaviorRequest, request: Request
    ) -> dict[str, str | float]:
        if body.behavior not in {"normal", "delay", "fail"}:
            raise MockServiceError(422, "INVALID_REQUEST", "The request is invalid.")
        behavior = _validated_behavior(body)
        state = _state(request)
        async with state.lock:
            state.ticketing_next = behavior
        return _behavior_response("ticketing", behavior)

    return router


def _validated_behavior(body: BehaviorRequest) -> NextBehavior:
    if body.behavior in {"delay", "timeout_after_accept"}:
        if body.delay_seconds is None:
            raise MockServiceError(422, "INVALID_REQUEST", "The request is invalid.")
        return NextBehavior(body.behavior, body.delay_seconds)
    if body.delay_seconds is not None:
        raise MockServiceError(422, "INVALID_REQUEST", "The request is invalid.")
    return NextBehavior(body.behavior)


def _behavior_response(service: str, behavior: NextBehavior) -> dict[str, str | float]:
    response: dict[str, str | float] = {"service": service, "behavior": behavior.name}
    if behavior.name in {"delay", "timeout_after_accept"}:
        response["delay_seconds"] = behavior.delay_seconds
    return response


def _state(request: Request) -> MockState:
    return cast(MockState, request.app.state.mock_state)
