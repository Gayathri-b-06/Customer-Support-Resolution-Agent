"""Guarded PostgreSQL tests for tool ownership and current-ticket scoping."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast
from uuid import UUID

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.clients.embedding_client import EmbeddingProvider
from app.clients.errors import ShippingUnavailableError
from app.clients.models import TrackingResult
from app.clients.shipping_client import ShippingClient
from app.db.models.models import Customer, Message, Order, Ticket, User
from app.domain.clock import FixedClock
from app.domain.enums import ComplaintCategory, MessageSenderRole, TicketStatus
from app.domain.tool_context import ToolRunContext
from app.services.agent_tool_service import AgentToolServices
from app.tools.read_tools import build_read_tools
from app.tools.registry import build_agent_tools
from app.tools.results import (
    PostedMessageData,
    TicketData,
    TicketMessagesData,
    ToolFailure,
    ToolSuccess,
)
from scripts.seed_data import seed_data

pytestmark = pytest.mark.integration

FIXED_NOW = datetime(2026, 11, 13, 10, 0, tzinfo=UTC)
CUSTOMER_A_EMAIL = "ananya.customer@example.test"
CUSTOMER_B_EMAIL = "bharat.customer@example.test"


class StubShippingClient:
    def get_tracking(self, display_id: str) -> TrackingResult:
        return TrackingResult(
            order_reference=display_id,
            status="delivered",
            carrier="Synthetic Carrier",
            tracking_reference="synthetic-tracking",
        )


class StubEmbeddingClient:
    model = "synthetic-embedding-model"

    def embed_many(
        self, texts: tuple[str, ...], *, input_type: str
    ) -> tuple[tuple[float, ...], ...]:
        del texts, input_type
        raise AssertionError("The ownership tests do not call the embedding provider.")


@pytest.fixture
def seeded_tool_engine(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_NOW)
    return migrated_engine


def _context_and_service(session: Session) -> tuple[ToolRunContext, AgentToolServices, UUID]:
    user = session.scalar(select(User).where(User.email == CUSTOMER_A_EMAIL))
    other_user = session.scalar(select(User).where(User.email == CUSTOMER_B_EMAIL))
    assert user is not None and other_user is not None
    customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
    other_customer = session.scalar(select(Customer).where(Customer.user_id == other_user.id))
    ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
    other_order = session.scalar(select(Order).where(Order.display_id == "ORD117"))
    assert customer is not None and other_customer is not None
    assert ticket is not None and other_order is not None
    services = AgentToolServices(
        session,
        cast(ShippingClient, StubShippingClient()),
        cast(EmbeddingProvider, StubEmbeddingClient()),
        FixedClock(FIXED_NOW),
    )
    context = services.build_context(user.id, ticket.display_id)
    assert context.customer_id == customer.id
    assert context.category is ComplaintCategory.REFUND_REQUEST
    return context, services, other_order.id


def test_foreign_order_is_same_not_found_for_all_order_status_read_tools(
    seeded_tool_engine: Engine,
) -> None:
    with Session(seeded_tool_engine) as session:
        context, services, foreign_order_id = _context_and_service(session)
        foreign_context = ToolRunContext(
            user_id=context.user_id,
            customer_id=context.customer_id,
            ticket_id=context.ticket_id,
            order_id=foreign_order_id,
            policy_date=context.policy_date,
            category=context.category,
        )
        tools = build_read_tools(foreign_context, services)

        failures = [
            tools[name].invoke({})
            for name in (
                "get_order",
                "get_return_status",
                "get_payment_status",
                "get_refund_status",
            )
        ]

        assert all(isinstance(result, ToolFailure) for result in failures)
        observed = {
            (result.error_code, result.message)
            for result in failures
            if isinstance(result, ToolFailure)
        }
        assert observed == {
            ("NOT_FOUND", "The requested record could not be verified.")
        }


def test_shipping_failure_returns_limitation_instead_of_order_guess(
    seeded_tool_engine: Engine,
) -> None:
    class DownShippingClient(StubShippingClient):
        def get_tracking(self, display_id: str) -> TrackingResult:
            del display_id
            raise ShippingUnavailableError

    with Session(seeded_tool_engine) as session:
        context, services, _other_order_id = _context_and_service(session)
        services._shipping_client = cast(ShippingClient, DownShippingClient())
        result = build_read_tools(context, services)["get_order"].invoke({})

        assert isinstance(result, ToolFailure)
        assert result.error_code == "SHIPPING_UNAVAILABLE"
        assert result.retryable is True
        assert "cannot verify" in result.message


def test_current_ticket_reads_and_agent_text_post_cannot_change_role_or_status(
    seeded_tool_engine: Engine,
) -> None:
    with Session(seeded_tool_engine) as session:
        context, services, _other_order_id = _context_and_service(session)
        tools = build_agent_tools("single_agent_baseline", context, services)
        by_name = {tool.name: tool for tool in tools}

        ticket_result = by_name["get_ticket"].invoke({})
        messages_result = by_name["get_ticket_messages"].invoke({})
        assert isinstance(ticket_result, ToolSuccess)
        ticket_data = cast(TicketData, ticket_result.data)
        assert ticket_data.display_id == "TKT-102"
        assert isinstance(messages_result, ToolSuccess)
        messages_data = cast(TicketMessagesData, messages_result.data)
        assert all(message.body for message in messages_data.messages)

        order_result = by_name["get_order"].invoke({})
        assert isinstance(order_result, ToolSuccess)

        before = session.scalar(select(Ticket).where(Ticket.id == context.ticket_id))
        assert before is not None
        original_status = TicketStatus(before.status)
        result = by_name["post_ticket_message"].invoke(
            {"body": "Synthetic agent update."}
        )
        assert isinstance(result, ToolSuccess)
        posted = cast(PostedMessageData, result.data)
        assert posted.sender_role == "agent"
        assert posted.body == "Synthetic agent update."

        session.expire_all()
        saved = session.scalar(
            select(Message)
            .where(
                Message.ticket_id == context.ticket_id,
                Message.body == "Synthetic agent update.",
            )
        )
        current_ticket = session.scalar(select(Ticket).where(Ticket.id == context.ticket_id))
        assert saved is not None and current_ticket is not None
        assert saved.sender_role == MessageSenderRole.AGENT.value
        assert saved.card_type is None and saved.card_payload is None
        assert TicketStatus(current_ticket.status) is original_status
        refreshed_messages = by_name["get_ticket_messages"].invoke({})
        assert isinstance(refreshed_messages, ToolSuccess)
        refreshed_data = cast(TicketMessagesData, refreshed_messages.data)
        assert any(message.body == "Synthetic agent update." for message in refreshed_data.messages)


def test_context_creation_uses_database_identity_and_is_immutable(
    seeded_tool_engine: Engine,
) -> None:
    with Session(seeded_tool_engine) as session:
        context, services, _other_order_id = _context_and_service(session)
        with pytest.raises((AttributeError, TypeError)):
            context.order_id = context.ticket_id  # type: ignore[misc]

        tools = build_read_tools(context, services)
        spoofed = tools["get_order"].invoke({"order_id": str(context.order_id)})
        assert isinstance(spoofed, ToolFailure)
        assert spoofed.error_code == "INVALID_TOOL_ARGUMENTS"
