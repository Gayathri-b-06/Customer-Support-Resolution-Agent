"""Customer ticket list, detail, and creation endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_clock,
    get_db_session,
    get_signed_in_customer_id,
    get_workflow_runner,
    require_customer,
)
from app.api.errors import openapi_error_responses
from app.db.models.models import Ticket, User
from app.domain.clock import Clock
from app.domain.enums import EvidenceKind, TicketStatus
from app.domain.status_messages import StatusMessageError
from app.schemas.tickets import (
    EvidenceSummary,
    TicketCreateRequest,
    TicketCreateResponse,
    TicketDetailResponse,
    TicketListItem,
    TicketListResponse,
)
from app.services import ticket_service
from app.workflows.runner import WorkflowRunner


def build_tickets_router() -> APIRouter:
    router = APIRouter(
        prefix="/tickets", tags=["tickets"], dependencies=[Depends(require_customer)]
    )

    @router.get(
        "",
        operation_id="listTickets",
        response_model=TicketListResponse,
        responses=openapi_error_responses(401, 403, 422, 500),
    )
    def list_tickets(
        status_filter: list[TicketStatus] | None = Query(
            default=None, alias="status", max_length=12
        ),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> TicketListResponse:
        rows, total = ticket_service.list_tickets(
            session,
            customer_id,
            limit,
            offset,
            tuple(dict.fromkeys(status.value for status in status_filter))
            if status_filter is not None
            else None,
        )
        return TicketListResponse(
            items=[
                _ticket_list_item(ticket, order_display_id)
                for ticket, order_display_id in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.post(
        "",
        operation_id="createTicket",
        response_model=TicketCreateResponse,
        response_model_exclude_none=True,
        status_code=status.HTTP_201_CREATED,
        responses=openapi_error_responses(401, 403, 404, 422, 500, 503),
    )
    def create_ticket(
        body: TicketCreateRequest,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
        current_user: User = Depends(require_customer),
        clock: Clock = Depends(get_clock),
        workflow_runner: WorkflowRunner | None = Depends(get_workflow_runner),
    ) -> TicketCreateResponse:
        ticket, order_display_id = ticket_service.create_ticket(
            session,
            customer_id,
            body.category,
            body.order_id,
            body.message,
            clock,
        )
        run_id = None
        run_status = None
        if workflow_runner is not None:
            started = workflow_runner.start(
                session,
                customer_id=customer_id,
                authenticated_user_id=current_user.id,
                ticket_display_id=ticket.display_id,
            )
            run_id = started.run.run_id
            run_status = started.run.status
            ticket, _order_display_id, _counts = ticket_service.get_ticket(
                session, customer_id, ticket.display_id
            )
        return TicketCreateResponse(
            display_id=ticket.display_id,
            category=ticket.category,  # type: ignore[arg-type]
            status=ticket.status,  # type: ignore[arg-type]
            status_text=ticket_service.ticket_status_text(TicketStatus(ticket.status)),
            summary=ticket.summary or "",
            order_id=order_display_id,
            created_at=ticket.created_at,
            updated_at=ticket.updated_at,
            run_id=run_id,
            run_status=run_status,
        )

    @router.get(
        "/{ticket_id}",
        operation_id="getTicket",
        response_model=TicketDetailResponse,
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def get_ticket(
        ticket_id: str,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> TicketDetailResponse:
        ticket, order_display_id, counts = ticket_service.get_ticket(
            session, customer_id, ticket_id
        )
        base = _ticket_list_item(ticket, order_display_id)
        return TicketDetailResponse(
            **base.model_dump(),
            evidence=[
                EvidenceSummary(kind=EvidenceKind(kind), count=count)
                for kind, count in sorted(counts.items())
            ],
        )

    return router


def _ticket_list_item(ticket: Ticket, order_display_id: str) -> TicketListItem:
    try:
        status_text = ticket_service.ticket_status_text(TicketStatus(ticket.status))
    except StatusMessageError:
        status_text = None
    return TicketListItem(
        display_id=ticket.display_id,
        category=ticket.category,  # type: ignore[arg-type]
        status=ticket.status,  # type: ignore[arg-type]
        status_text=status_text,
        summary=ticket.summary,
        order_id=order_display_id,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
    )
