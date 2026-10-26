"""Read-only order queries scoped to the signed-in customer."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.models import Order, OrderItem


def list_for_customer(
    session: Session, customer_id: UUID, limit: int, offset: int
) -> tuple[list[Order], int]:
    total = session.scalar(
        select(func.count()).select_from(Order).where(Order.customer_id == customer_id)
    ) or 0
    rows = session.scalars(
        select(Order)
        .where(Order.customer_id == customer_id)
        .order_by(Order.created_at.desc(), Order.display_id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


def items_for_order(session: Session, order_id: UUID) -> list[OrderItem]:
    return list(
        session.scalars(
            select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.id)
        )
    )


def get_for_ticket_and_customer(
    session: Session, order_id: UUID, customer_id: UUID
) -> Order | None:
    return session.scalar(
        select(Order).where(Order.id == order_id, Order.customer_id == customer_id)
    )
