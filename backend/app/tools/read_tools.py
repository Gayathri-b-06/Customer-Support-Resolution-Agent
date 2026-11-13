"""Strict, current-run-only read tools for the agent tool layer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel, ValidationError

from app.domain.enums import (
    ComplaintCategory,
    InspectionStatus,
    MessageSenderRole,
    ReturnStatus,
    TicketStatus,
)
from app.domain.tool_context import ToolRunContext
from app.services.agent_tool_service import AgentToolServiceError, AgentToolServices
from app.services.ownership import NotFoundError
from app.tools.results import (
    EmptyToolInput,
    OrderData,
    OrderItemData,
    PolicyPassageData,
    PolicySearchData,
    RefundOperationData,
    RefundStatusData,
    ReturnStatusData,
    SavedMessageData,
    SearchPolicyInput,
    StrictToolInput,
    TicketData,
    TicketMessagesData,
    ToolFailure,
    ToolSuccess,
)

ToolOutput = ToolSuccess[BaseModel] | ToolFailure
ToolHandler = Callable[[BaseModel], ToolOutput]


@dataclass(frozen=True)
class AgentTool:
    """A tool object with its own closed argument schema and code-bound context."""

    name: str
    description: str
    arguments_model: type[StrictToolInput]
    _handler: ToolHandler
    read_only: bool = True

    def invoke(self, arguments: object) -> ToolOutput:
        try:
            parsed = self.arguments_model.model_validate(arguments)
        except ValidationError:
            return ToolFailure(
                error_code="INVALID_TOOL_ARGUMENTS",
                retryable=False,
                message="The tool arguments are invalid.",
            )
        try:
            return self._handler(parsed)
        except NotFoundError:
            return ToolFailure(
                error_code="NOT_FOUND",
                retryable=False,
                message="The requested record could not be verified.",
            )
        except AgentToolServiceError as error:
            return ToolFailure(
                error_code=error.code,
                retryable=error.retryable,
                message=error.safe_message,
            )


def build_read_tools(
    context: ToolRunContext, services: AgentToolServices
) -> dict[str, AgentTool]:
    """Bind code-created context and service functions into immutable tool objects."""
    return {
        "get_order": AgentTool(
            "get_order",
            "Read the current verified order and shipment details.",
            EmptyToolInput,
            lambda _args: _order_result(services, context),
        ),
        "get_return_status": AgentTool(
            "get_return_status",
            "Read the current order's return and inspection status.",
            EmptyToolInput,
            lambda _args: _return_result(services, context),
        ),
        "get_payment_status": AgentTool(
            "get_payment_status",
            "Check whether verified payment status is available for the current order.",
            EmptyToolInput,
            lambda _args: services.get_payment_status(context),
        ),
        "get_refund_status": AgentTool(
            "get_refund_status",
            "Read recorded refund operations for the current order.",
            EmptyToolInput,
            lambda _args: _refund_result(services, context),
        ),
        "search_policy": AgentTool(
            "search_policy",
            "Search policy passages for the current ticket category and policy date.",
            SearchPolicyInput,
            lambda args: _policy_result(services, context, args),
        ),
        "get_ticket": AgentTool(
            "get_ticket",
            "Read the current verified ticket.",
            EmptyToolInput,
            lambda _args: _ticket_result(services, context),
        ),
        "get_ticket_messages": AgentTool(
            "get_ticket_messages",
            "Read messages on the current verified ticket only.",
            EmptyToolInput,
            lambda _args: _messages_result(services, context),
        ),
    }


def _order_result(services: AgentToolServices, context: ToolRunContext) -> ToolOutput:
    order, items, tracking = services.get_order(context)
    return ToolSuccess[OrderData](
        data=OrderData(
            display_id=order.display_id,
            order_status=order.status,
            shipment_status=tracking.status,
            carrier=tracking.carrier,
            tracking_reference=tracking.tracking_reference,
            estimated_delivery=tracking.estimated_delivery,
            currency="INR",
            paid_amount_minor=order.paid_amount_minor,
            items=tuple(
                OrderItemData(
                    product_name=item.product_name,
                    quantity=item.quantity,
                    paid_amount_minor=item.paid_amount_minor,
                )
                for item in items
            ),
        )
    )


def _return_result(services: AgentToolServices, context: ToolRunContext) -> ToolOutput:
    current_return = services.get_return_status(context)
    return ToolSuccess[ReturnStatusData](
        data=ReturnStatusData(
            status=(
                ReturnStatus(current_return.status)
                if current_return is not None
                else ReturnStatus.NOT_REQUESTED
            ),
            inspection_status=(
                InspectionStatus(current_return.inspection_status)
                if current_return is not None
                else InspectionStatus.NOT_INSPECTED
            ),
            requested_at=current_return.requested_at if current_return is not None else None,
            received_at=current_return.received_at if current_return is not None else None,
        )
    )


def _refund_result(services: AgentToolServices, context: ToolRunContext) -> ToolOutput:
    operations = services.get_refund_status(context)
    return ToolSuccess[RefundStatusData](
        data=RefundStatusData(
            operations=tuple(
                RefundOperationData(
                    status=operation.status,
                    amount_minor=operation.amount_minor,
                    currency=operation.currency,
                )
                for operation in operations
            )
        )
    )


def _policy_result(
    services: AgentToolServices, context: ToolRunContext, arguments: BaseModel
) -> ToolOutput:
    query = cast(SearchPolicyInput, arguments).query
    result = services.search_policy(context, query)
    if result.reason_code is not None:
        return ToolFailure(
            error_code=result.reason_code.value,
            retryable=False,
            message="No unambiguous policy version applies to this request.",
        )
    return ToolSuccess[PolicySearchData](
        data=PolicySearchData(
            passages=tuple(
                PolicyPassageData(
                    document=passage.document,
                    version=passage.version,
                    section=passage.section,
                    content=passage.content,
                )
                for passage in result.passages
            ),
            keyword_only=result.keyword_only,
        )
    )


def _ticket_result(services: AgentToolServices, context: ToolRunContext) -> ToolOutput:
    ticket = services.get_ticket(context)
    return ToolSuccess[TicketData](
        data=TicketData(
            display_id=ticket.display_id,
            category=ComplaintCategory(ticket.category),
            status=TicketStatus(ticket.status),
            summary=ticket.summary or "",
            created_at=ticket.created_at,
            updated_at=ticket.updated_at,
        )
    )


def _messages_result(services: AgentToolServices, context: ToolRunContext) -> ToolOutput:
    messages = services.get_ticket_messages(context)
    return ToolSuccess[TicketMessagesData](
        data=TicketMessagesData(
            messages=tuple(
                SavedMessageData(
                    sender_role=MessageSenderRole(message.sender_role),
                    body=message.body,
                    card_type=message.card_type,
                    card_payload=message.card_payload,
                    created_at=message.created_at,
                )
                for message in messages
            )
        )
    )
