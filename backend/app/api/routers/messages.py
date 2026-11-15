"""Customer reads and writes for ticket conversation messages."""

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
from app.db.models.models import Message, User
from app.domain.clock import Clock
from app.schemas.messages import (
    CustomerMessageCreateRequest,
    MessageListResponse,
    MessageResponse,
)
from app.services import message_service
from app.workflows.runner import WorkflowRunner


def build_messages_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_customer)])

    @router.get(
        "/tickets/{ticket_id}/messages",
        operation_id="listMessages",
        response_model=MessageListResponse,
        tags=["messages"],
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def list_messages(
        ticket_id: str,
        limit: int = Query(default=200, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> MessageListResponse:
        # I use a generous first page now; the chat screen will define pagination UX.
        messages, total = message_service.list_customer_messages(
            session, customer_id, ticket_id, limit, offset
        )
        return MessageListResponse(
            items=[_message_response(message) for message in messages],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.post(
        "/tickets/{ticket_id}/messages",
        operation_id="createMessage",
        response_model=MessageResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["messages"],
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def post_message(
        ticket_id: str,
        request: CustomerMessageCreateRequest,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
        current_user: User = Depends(require_customer),
        workflow_runner: WorkflowRunner | None = Depends(get_workflow_runner),
        clock: Clock = Depends(get_clock),
    ) -> MessageResponse:
        message = message_service.post_customer_message(
            session, customer_id, ticket_id, request.body, clock
        )
        if workflow_runner is not None:
            workflow_runner.resume_waiting_for_ticket(
                session,
                customer_id=customer_id,
                authenticated_user_id=current_user.id,
                ticket_display_id=ticket_id,
                customer_reply=message.body,
            )
        return _message_response(message)

    return router


def _message_response(message: Message) -> MessageResponse:
    return MessageResponse(
        id=message.id,
        sender_role=message.sender_role,  # type: ignore[arg-type]
        body=message.body,
        card_type=message.card_type,
        card_payload=message.card_payload,
        attachment_id=message.attachment_id,
        created_at=message.created_at,
    )
