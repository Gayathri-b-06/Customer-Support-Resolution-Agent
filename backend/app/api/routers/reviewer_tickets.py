"""Reviewer-only read route for the all-tickets listing."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_reviewer
from app.api.errors import openapi_error_responses
from app.domain.enums import ComplaintCategory, TicketStatus
from app.schemas.reviewer_tickets import ReviewerTicketItem, ReviewerTicketListResponse
from app.services import reviewer_ticket_service


def build_reviewer_tickets_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_reviewer)])

    @router.get(
        "/reviewer/tickets",
        operation_id="listReviewerTickets",
        response_model=ReviewerTicketListResponse,
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 422, 500),
    )
    def list_reviewer_tickets(
        status_filter: TicketStatus | None = Query(default=None, alias="status"),
        category_filter: ComplaintCategory | None = Query(default=None, alias="category"),
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db_session),
    ) -> ReviewerTicketListResponse:
        rows, total = reviewer_ticket_service.list_reviewer_tickets(
            session, limit, offset, status_filter, category_filter
        )
        return ReviewerTicketListResponse(
            items=[
                ReviewerTicketItem(
                    display_id=row.display_id,
                    category=row.category,
                    order_display_id=row.order_display_id,
                    customer_name=row.customer_name,
                    status=row.status,
                    updated_at=row.updated_at,
                )
                for row in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    return router
