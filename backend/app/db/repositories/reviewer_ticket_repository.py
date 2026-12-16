"""Query the minimal public fields for the reviewer all-tickets listing."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.models import Customer, Order, Ticket


ReviewerTicketRow = tuple[str, str, str, str, str, datetime]


def list_all_tickets(
    session: Session,
    limit: int,
    offset: int,
    status_filter: str | None,
    category_filter: str | None,
) -> tuple[list[ReviewerTicketRow], int]:
    filters = []
    if status_filter is not None:
        filters.append(Ticket.status == status_filter)
    if category_filter is not None:
        filters.append(Ticket.category == category_filter)

    total = session.scalar(select(func.count()).select_from(Ticket).where(*filters)) or 0
    statement = (
        select(
            Ticket.display_id,
            Ticket.category,
            Order.display_id,
            Customer.name,
            Ticket.status,
            Ticket.updated_at,
        )
        .join(Order, Order.id == Ticket.order_id)
        .join(Customer, Customer.id == Ticket.customer_id)
        .where(*filters)
        .order_by(Ticket.updated_at.desc(), Ticket.display_id.asc())
        .limit(limit)
        .offset(offset)
    )
    rows = session.execute(statement).all()
    return [
        (display_id, category, order_display_id, customer_name, status, updated_at)
        for display_id, category, order_display_id, customer_name, status, updated_at in rows
    ], total
