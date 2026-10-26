"""Customer-scoped order reads."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models.models import Order
from app.db.repositories import order_repository
from app.services.ownership import order_for_customer


def list_orders(
    session: Session, customer_id: UUID, limit: int, offset: int
) -> tuple[list[Order], int]:
    return order_repository.list_for_customer(session, customer_id, limit, offset)


def get_order(session: Session, customer_id: UUID, display_id: str) -> Order:
    return order_for_customer(session, customer_id, display_id)
