"""Customer polling for the status of an owned workflow run."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_session, get_signed_in_customer_id
from app.api.errors import openapi_error_responses
from app.db.models.models import User
from app.db.repositories import audit_repository, reviewer_repository
from app.domain.enums import Role
from app.schemas.runs import RunEventItem, RunEventsResponse, RunStatusResponse
from app.services import audit_service, run_service
from app.services.ownership import (
    CustomerProfileMissingError,
    NotFoundError,
    customer_for_user,
)


def build_runs_router() -> APIRouter:
    router = APIRouter(prefix="/runs", tags=["runs"])

    @router.get(
        "/{run_id}",
        operation_id="getRun",
        response_model=RunStatusResponse,
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def get_run(
        run_id: UUID,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> RunStatusResponse:
        run = run_service.run_status_for_customer(session, customer_id, run_id)
        return RunStatusResponse(
            run_id=run.run_id,
            status=run.status,
            ticket_display_id=run.ticket_display_id,
            ticket_status=run.ticket_status,
        )

    @router.get(
        "/{run_id}/events",
        operation_id="listRunEvents",
        response_model=RunEventsResponse,
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def list_run_events(
        run_id: UUID,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db_session),
        current_user: User = Depends(get_current_user),
    ) -> RunEventsResponse:
        customer_id = None
        if current_user.role == Role.CUSTOMER.value:
            try:
                customer_id = customer_for_user(session, current_user.id).id
            except CustomerProfileMissingError:
                raise NotFoundError from None
            run_service.run_status_for_customer(session, customer_id, run_id)
        elif current_user.role == Role.REVIEWER.value:
            ticket_id = audit_repository.run_ticket_id(session, run_id)
            if ticket_id is None or not reviewer_repository.ticket_visible_in_queue(
                session, ticket_id
            ):
                raise NotFoundError
        else:
            raise NotFoundError
        items, total = audit_service.timeline_for_run(
            session, run_id, limit, offset, customer_id=customer_id
        )
        return RunEventsResponse(
            items=[
                RunEventItem(
                    id=item.id,
                    label=item.label,
                    created_at=item.created_at,
                    payload=item.payload,
                )
                for item in items
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    return router
