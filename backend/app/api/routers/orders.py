"""Customer order list and detail endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, get_signed_in_customer_id, require_customer
from app.api.errors import openapi_error_responses
from app.db.models.models import Order
from app.db.repositories import order_repository
from app.schemas.orders import OrderItemResponse, OrderListResponse, OrderResponse
from app.services import order_service


def build_orders_router() -> APIRouter:
    router = APIRouter(prefix="/orders", tags=["orders"], dependencies=[Depends(require_customer)])

    @router.get(
        "",
        operation_id="listOrders",
        response_model=OrderListResponse,
        responses=openapi_error_responses(401, 403, 422, 500),
    )
    def list_orders(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> OrderListResponse:
        orders, total = order_service.list_orders(session, customer_id, limit, offset)
        return OrderListResponse(
            items=[_order_response(session, order) for order in orders],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.get(
        "/{order_id}",
        operation_id="getOrder",
        response_model=OrderResponse,
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def get_order(
        order_id: str,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> OrderResponse:
        order = order_service.get_order(session, customer_id, order_id)
        return _order_response(session, order)

    return router


def _order_response(session: Session, order: Order) -> OrderResponse:
    # The service has already applied the customer filter before this projection is built.
    items = order_repository.items_for_order(session, order.id)
    return OrderResponse(
        display_id=order.display_id,
        status=order.status,
        shipment_status=order.shipment_status,
        currency=order.currency,
        paid_amount_minor=order.paid_amount_minor,
        delivered_at=order.delivered_at,
        estimated_delivery=order.estimated_delivery,
        items=[
            OrderItemResponse(
                product_name=item.product_name,
                quantity=item.quantity,
                paid_amount_minor=item.paid_amount_minor,
            )
            for item in items
        ],
    )
