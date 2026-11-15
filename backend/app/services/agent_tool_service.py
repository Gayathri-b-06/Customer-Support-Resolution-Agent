"""Verified service operations used by the typed agent tools."""

from __future__ import annotations

from typing import NoReturn, Protocol
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clients.embedding_client import EmbeddingProvider
from app.clients.errors import ProviderClientError
from app.clients.models import TrackingResult
from app.db.models.models import Message, Order, OrderItem, RefundOperation, Return, Ticket
from app.db.repositories import eligibility_repository, message_repository, order_repository
from app.domain.clock import Clock, business_date_from_utc
from app.domain.enums import ComplaintCategory
from app.domain.tool_context import ToolRunContext
from app.policies.retrieval import PolicyRetrievalResult, retrieve_policy
from app.services.message_service import add_internal_message
from app.services.ownership import (
    CustomerProfileMissingError,
    NotFoundError,
    customer_for_user,
    order_for_customer_context,
    order_for_customer_ticket,
    ticket_for_customer,
    ticket_for_customer_context,
)


class AgentToolServiceError(Exception):
    """A safe service failure that can be returned to an agent as structured data."""

    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.safe_message = message
        self.retryable = retryable


class ShippingProvider(Protocol):
    def get_tracking(self, display_id: str) -> TrackingResult: ...


class AgentToolServices:
    """Apply ownership and business-service rules before any tool returns data."""

    def __init__(
        self,
        session: Session,
        shipping_client: ShippingProvider,
        embedding_client: EmbeddingProvider,
        clock: Clock,
    ) -> None:
        self._session = session
        self._shipping_client = shipping_client
        self._embedding_client = embedding_client
        self._clock = clock

    def build_context(self, user_id: UUID, ticket_display_id: str) -> ToolRunContext:
        """Derive all run identifiers and policy selectors from owned database rows."""
        try:
            customer = customer_for_user(self._session, user_id)
            ticket = ticket_for_customer(self._session, customer.id, ticket_display_id)
            order = order_for_customer_ticket(self._session, customer.id, ticket_display_id)
        except (CustomerProfileMissingError, NotFoundError):
            raise NotFoundError from None
        return ToolRunContext(
            user_id=user_id,
            customer_id=customer.id,
            ticket_id=ticket.id,
            order_id=order.id,
            policy_date=business_date_from_utc(order.purchased_at),
            category=ComplaintCategory(ticket.category),
        )

    def get_order(
        self, context: ToolRunContext
    ) -> tuple[Order, tuple[OrderItem, ...], TrackingResult]:
        order = self._owned_order(context)
        items = tuple(order_repository.items_for_order(self._session, order.id))
        try:
            tracking = self._shipping_client.get_tracking(order.display_id)
        except ProviderClientError as error:
            raise AgentToolServiceError(
                "SHIPPING_UNAVAILABLE",
                "Shipping details are unavailable, so I cannot verify the current shipment status.",
                retryable=error.retryable,
            ) from None
        return order, items, tracking

    def get_return_status(self, context: ToolRunContext) -> Return | None:
        order = self._owned_order(context)
        returns = eligibility_repository.list_returns_for_order(self._session, order.id)
        if len(returns) > 1:
            raise AgentToolServiceError(
                "FACTS_CONFLICT",
                "The return record is ambiguous, so its status cannot be verified.",
                retryable=False,
            )
        return returns[0] if returns else None

    def get_payment_status(self, context: ToolRunContext) -> NoReturn:
        self._owned_order(context)
        raise AgentToolServiceError(
            "PAYMENT_STATUS_UNAVAILABLE",
            "A verified payment-status source is not available yet.",
            retryable=False,
        )

    def get_refund_status(self, context: ToolRunContext) -> tuple[RefundOperation, ...]:
        order = self._owned_order(context)
        return eligibility_repository.list_order_refund_operations(self._session, order.id)

    def search_policy(self, context: ToolRunContext, query: str) -> PolicyRetrievalResult:
        self._owned_ticket(context)
        try:
            return retrieve_policy(
                self._session.connection(),
                self._embedding_client,
                category=context.category,
                policy_date=context.policy_date,
                query=query,
            )
        except SQLAlchemyError:
            raise AgentToolServiceError(
                "POLICY_RETRIEVAL_UNAVAILABLE",
                "Policy search is temporarily unavailable.",
                retryable=True,
            ) from None

    def get_ticket(self, context: ToolRunContext) -> Ticket:
        return self._owned_ticket(context)

    def get_ticket_messages(self, context: ToolRunContext) -> tuple[Message, ...]:
        ticket = self._owned_ticket(context)
        return message_repository.all_for_ticket(self._session, ticket.id)

    def post_ticket_message(self, context: ToolRunContext, body: str) -> Message:
        ticket = self._owned_ticket(context)
        try:
            return add_internal_message(
                self._session,
                ticket.id,
                "agent",
                body,
                self._clock,
            )
        except NotFoundError:
            raise NotFoundError from None

    def _owned_order(self, context: ToolRunContext) -> Order:
        self._verify_identity(context)
        return order_for_customer_context(
            self._session, context.customer_id, context.order_id, context.ticket_id
        )

    def _owned_ticket(self, context: ToolRunContext) -> Ticket:
        self._verify_identity(context)
        return ticket_for_customer_context(
            self._session, context.customer_id, context.ticket_id, context.order_id
        )

    def _verify_identity(self, context: ToolRunContext) -> None:
        try:
            customer = customer_for_user(self._session, context.user_id)
        except CustomerProfileMissingError:
            raise NotFoundError from None
        if customer.id != context.customer_id:
            raise NotFoundError
