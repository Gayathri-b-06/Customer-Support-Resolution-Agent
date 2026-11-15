"""Customer polling for the status of an owned workflow run."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, get_signed_in_customer_id, require_customer
from app.api.errors import openapi_error_responses
from app.schemas.runs import RunStatusResponse
from app.services import run_service


def build_runs_router() -> APIRouter:
    router = APIRouter(prefix="/runs", tags=["runs"], dependencies=[Depends(require_customer)])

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

    return router
