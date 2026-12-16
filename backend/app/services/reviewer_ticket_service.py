"""Reviewer-facing read service for paged ticket summaries."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.db.repositories import reviewer_ticket_repository
from app.domain.enums import ComplaintCategory, TicketStatus


@dataclass(frozen=True)
class ReviewerTicketView:
    display_id: str
    category: ComplaintCategory
    order_display_id: str
    customer_name: str
    status: TicketStatus
    updated_at: datetime


def list_reviewer_tickets(
    session: Session,
    limit: int,
    offset: int,
    status_filter: TicketStatus | None,
    category_filter: ComplaintCategory | None,
) -> tuple[list[ReviewerTicketView], int]:
    rows, total = reviewer_ticket_repository.list_all_tickets(
        session,
        limit,
        offset,
        status_filter.value if status_filter is not None else None,
        category_filter.value if category_filter is not None else None,
    )
    return [
        ReviewerTicketView(
            display_id=display_id,
            category=ComplaintCategory(category),
            order_display_id=order_display_id,
            customer_name=customer_name,
            status=TicketStatus(ticket_status),
            updated_at=updated_at,
        )
        for (
            display_id,
            category,
            order_display_id,
            customer_name,
            ticket_status,
            updated_at,
        ) in rows
    ], total
