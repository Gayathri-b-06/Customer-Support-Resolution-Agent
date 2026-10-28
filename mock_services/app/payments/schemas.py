"""Typed refund requests and responses for the payment provider mock."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

ReferenceText = Annotated[StrictStr, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$")]


class RefundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    order_reference: ReferenceText
    return_reference: ReferenceText
    amount_minor: Annotated[StrictInt, Field(gt=0)]
    currency: Literal["INR"]


class RefundOperationResponse(BaseModel):
    provider_reference: str
    order_reference: str
    return_reference: str
    amount_minor: int
    currency: Literal["INR"]
    status: Literal["accepted", "pending", "confirmed", "rejected"]
