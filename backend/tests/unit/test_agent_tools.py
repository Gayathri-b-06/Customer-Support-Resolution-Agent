"""Unit tests for strict tool schemas, safe results, and explicit allowlists."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import NoReturn, cast
from uuid import uuid4

import pytest

from app.clients.models import TrackingResult
from app.db.models.models import Message, Order, OrderItem, RefundOperation, Return, Ticket
from app.domain.enums import ComplaintCategory
from app.domain.tool_context import ToolRunContext
from app.policies.retrieval import PolicyRetrievalResult, RetrievedPolicyPassage
from app.services.agent_tool_service import AgentToolServiceError, AgentToolServices
from app.tools.read_tools import AgentTool, build_read_tools
from app.tools.registry import (
    AGENT_TOOL_ALLOWLISTS,
    READ_TOOL_NAMES,
    UnknownAgentToolsetError,
    build_agent_tools,
)
from app.tools.results import (
    EmptyToolInput,
    PostTicketMessageInput,
    RefundStatusData,
    ReturnStatusData,
    SearchPolicyInput,
    ToolFailure,
    ToolSuccess,
)

NOW = datetime(2026, 11, 13, 10, 0, tzinfo=UTC)
CONTEXT = ToolRunContext(
    user_id=uuid4(),
    customer_id=uuid4(),
    ticket_id=uuid4(),
    order_id=uuid4(),
    policy_date=date(2026, 10, 20),
    category=ComplaintCategory.REFUND_REQUEST,
)


class StubServices(AgentToolServices):
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.order = SimpleNamespace(
            display_id="ORD102",
            status="delivered",
            paid_amount_minor=249900,
        )
        self.item = SimpleNamespace(
            product_name="Synthetic headphones", quantity=1, paid_amount_minor=249900
        )
        self.tracking = TrackingResult(
            order_reference="ORD102",
            status="delivered",
            carrier="Synthetic Carrier",
            tracking_reference="tracking-102",
            estimated_delivery=NOW,
        )
        self.ticket = SimpleNamespace(
            display_id="TKT-102",
            category="refund_request",
            status="received",
            summary="Synthetic issue",
            created_at=NOW,
            updated_at=NOW,
        )
        self.message = SimpleNamespace(
            sender_role="agent",
            body="I am checking the verified details.",
            card_type=None,
            card_payload=None,
            created_at=NOW,
        )

    def get_order(
        self, context: ToolRunContext
    ) -> tuple[Order, tuple[OrderItem, ...], TrackingResult]:
        self.calls.append(("get_order", context))
        return cast(Order, self.order), (cast(OrderItem, self.item),), self.tracking

    def get_return_status(self, context: ToolRunContext) -> Return | None:
        self.calls.append(("get_return_status", context))
        return None

    def get_payment_status(self, context: ToolRunContext) -> NoReturn:
        self.calls.append(("get_payment_status", context))
        raise AgentToolServiceError(
            "PAYMENT_STATUS_UNAVAILABLE",
            "A verified payment-status source is not available yet.",
            retryable=False,
        )

    def get_refund_status(self, context: ToolRunContext) -> tuple[RefundOperation, ...]:
        self.calls.append(("get_refund_status", context))
        return ()

    def search_policy(self, context: ToolRunContext, query: str) -> PolicyRetrievalResult:
        self.calls.append(("search_policy", (context, query)))
        return PolicyRetrievalResult(
            passages=(
                RetrievedPolicyPassage(
                    document="refund-eligibility",
                    version="v2",
                    section="R3",
                    content="Synthetic policy passage.",
                ),
            )
        )

    def get_ticket(self, context: ToolRunContext) -> Ticket:
        self.calls.append(("get_ticket", context))
        return cast(Ticket, self.ticket)

    def get_ticket_messages(self, context: ToolRunContext) -> tuple[Message, ...]:
        self.calls.append(("get_ticket_messages", context))
        return (cast(Message, self.message),)

    def post_ticket_message(self, context: ToolRunContext, body: str) -> Message:
        self.calls.append(("post_ticket_message", (context, body)))
        self.message.body = body
        return cast(Message, self.message)


def _services() -> AgentToolServices:
    return cast(AgentToolServices, StubServices())


def test_each_tool_input_schema_is_closed_and_requires_every_declared_field() -> None:
    services = _services()
    tools = build_read_tools(CONTEXT, services)
    from app.tools.write_tools import build_write_tools

    tools.update(build_write_tools(CONTEXT, services))

    assert set(tools) == {*READ_TOOL_NAMES, "post_ticket_message"}
    for tool in tools.values():
        schema = tool.arguments_model.model_json_schema()
        assert schema["additionalProperties"] is False
        assert set(schema.get("required", ())) == set(schema.get("properties", {}))

    assert SearchPolicyInput.model_json_schema()["required"] == ["query"]
    assert PostTicketMessageInput.model_json_schema()["required"] == ["body"]
    assert EmptyToolInput.model_json_schema().get("properties", {}) == {}


@pytest.mark.parametrize(
    "tool_name,spoofed_arguments",
    [
        ("get_order", {"customer_id": str(uuid4())}),
        ("get_return_status", {"user_id": str(uuid4())}),
        ("get_payment_status", {"order_id": str(uuid4())}),
        ("get_refund_status", {"customer_id": str(uuid4())}),
        ("get_ticket", {"ticket_id": str(uuid4())}),
        ("get_ticket_messages", {"ticket_id": str(uuid4())}),
    ],
)
def test_model_supplied_identifiers_are_rejected_and_context_is_unchanged(
    tool_name: str, spoofed_arguments: dict[str, str]
) -> None:
    services = _services()
    tool = build_read_tools(CONTEXT, services)[tool_name]
    before = CONTEXT

    result = tool.invoke(spoofed_arguments)

    assert isinstance(result, ToolFailure)
    assert result.error_code == "INVALID_TOOL_ARGUMENTS"
    assert services.calls == []  # type: ignore[attr-defined]
    assert CONTEXT is before


@pytest.mark.parametrize(
    "extra",
    [
        {"sender_role": "system"},
        {"card_type": "refund_proposal"},
        {"card_payload": {"amount_minor": 1}},
        {"amount_minor": 1},
    ],
)
def test_agent_message_rejects_sender_card_and_amount_fields(extra: dict[str, object]) -> None:
    services = _services()
    from app.tools.write_tools import build_write_tools

    tool = build_write_tools(CONTEXT, services)["post_ticket_message"]
    result = tool.invoke({"body": "Synthetic agent text.", **extra})

    assert isinstance(result, ToolFailure)
    assert result.error_code == "INVALID_TOOL_ARGUMENTS"
    assert not services.calls  # type: ignore[attr-defined]


def test_order_tool_returns_verified_shipping_or_typed_limitation() -> None:
    services = StubServices()
    tool = build_read_tools(CONTEXT, cast(AgentToolServices, services))["get_order"]
    success = tool.invoke({})
    assert isinstance(success, ToolSuccess)
    data = cast(dict[str, object], success.model_dump()["data"])
    assert data["display_id"] == "ORD102"

    class DownServices(StubServices):
        def get_order(
            self, context: ToolRunContext
        ) -> tuple[Order, tuple[OrderItem, ...], TrackingResult]:
            del context
            raise AgentToolServiceError(
                "SHIPPING_UNAVAILABLE",
                "Shipping details are unavailable, so I cannot verify the current shipment status.",
                retryable=True,
            )

    down_tool = build_read_tools(CONTEXT, cast(AgentToolServices, DownServices()))[
        "get_order"
    ]
    failure = down_tool.invoke({})
    assert isinstance(failure, ToolFailure)
    assert failure.error_code == "SHIPPING_UNAVAILABLE"
    assert failure.retryable is True
    assert "cannot verify" in failure.message


def test_search_policy_uses_context_category_and_date_not_model_arguments() -> None:
    services = StubServices()
    tool = build_read_tools(CONTEXT, cast(AgentToolServices, services))["search_policy"]
    result = tool.invoke({"query": "synthetic return question"})

    assert isinstance(result, ToolSuccess)
    assert services.calls == [
        ("search_policy", (CONTEXT, "synthetic return question"))
    ]
    invalid_result = tool.invoke(
        {
            "query": "synthetic return question",
            "policy_date": "2099-01-01",
            "category": "damaged_item",
        }
    )
    assert isinstance(invalid_result, ToolFailure)
    assert invalid_result.error_code == "INVALID_TOOL_ARGUMENTS"


def test_payment_status_returns_typed_unavailable_result() -> None:
    tool = build_read_tools(CONTEXT, _services())["get_payment_status"]
    result = tool.invoke({})

    assert isinstance(result, ToolFailure)
    assert result.error_code == "PAYMENT_STATUS_UNAVAILABLE"
    assert result.retryable is False


def test_return_and_refund_status_tools_return_typed_success_values() -> None:
    services = StubServices()
    tools = build_read_tools(CONTEXT, cast(AgentToolServices, services))

    return_result = tools["get_return_status"].invoke({})
    refund_result = tools["get_refund_status"].invoke({})

    assert isinstance(return_result, ToolSuccess)
    return_data = cast(ReturnStatusData, return_result.data)
    assert return_data.status.value == "not_requested"
    assert return_data.inspection_status.value == "not_inspected"
    assert isinstance(refund_result, ToolSuccess)
    refund_data = cast(RefundStatusData, refund_result.data)
    assert refund_data.operations == ()


def test_registry_exposes_only_explicit_agent_allowlists() -> None:
    services = _services()
    expected = {
        "single_agent_baseline": {*READ_TOOL_NAMES, "post_ticket_message"},
        "investigation": set(READ_TOOL_NAMES),
        "policy": {"search_policy"},
        "resolution": set(),
    }
    for agent_name, names in expected.items():
        tools = build_agent_tools(agent_name, CONTEXT, services)
        assert {tool.name for tool in tools} == names
        assert all(isinstance(tool, AgentTool) for tool in tools)

    all_names = {name for names in AGENT_TOOL_ALLOWLISTS.values() for name in names}
    assert "update_ticket" not in all_names
    assert "create_refund_proposal" not in {
        name for names in AGENT_TOOL_ALLOWLISTS.values() for name in names
    }
    assert "execute_approved_refund" not in {
        name for names in AGENT_TOOL_ALLOWLISTS.values() for name in names
    }
    assert not hasattr(services, "execute_approved_refund")
    with pytest.raises(UnknownAgentToolsetError):
        build_agent_tools("unknown", CONTEXT, services)


def test_context_is_frozen_and_required_fields_are_explicit() -> None:
    with pytest.raises((AttributeError, TypeError)):
        CONTEXT.category = ComplaintCategory.DAMAGED_ITEM  # type: ignore[misc]

    assert set(ToolRunContext.__dataclass_fields__) == {
        "user_id",
        "customer_id",
        "ticket_id",
        "order_id",
        "policy_date",
        "category",
    }


def test_post_tool_saves_text_only_as_agent() -> None:
    services = StubServices()
    from app.tools.write_tools import build_write_tools

    tool = build_write_tools(CONTEXT, cast(AgentToolServices, services))["post_ticket_message"]
    result = tool.invoke({"body": "  Synthetic agent update.  "})

    assert isinstance(result, ToolSuccess)
    message_data = cast(object, result.data)
    assert getattr(message_data, "sender_role") == "agent"
    assert getattr(message_data, "body") == "Synthetic agent update."
    assert services.calls[-1] == (
        "post_ticket_message",
        (CONTEXT, "Synthetic agent update."),
    )


def test_invalid_tool_payload_does_not_echo_user_content() -> None:
    tool = AgentTool(
        name="empty",
        description="test",
        arguments_model=EmptyToolInput,
        _handler=lambda _args: ToolFailure(
            error_code="UNUSED", retryable=False, message="Invalid."
        ),
    )
    result = tool.invoke({"secret": "synthetic-private-value"})
    assert isinstance(result, ToolFailure)
    assert "synthetic-private-value" not in result.model_dump_json()
