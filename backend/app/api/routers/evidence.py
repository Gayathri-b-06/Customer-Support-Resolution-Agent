"""Customer evidence upload/list routes and queue-scoped reviewer downloads."""

from collections.abc import Iterator
from typing import BinaryIO
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import (
    get_app_settings,
    get_clock,
    get_current_user,
    get_db_session,
    get_signed_in_customer_id,
    get_workflow_runner,
    require_customer,
)
from app.api.errors import ApiError, openapi_error_responses
from app.config import Settings
from app.db.models.models import TicketEvidence, User
from app.domain.clock import Clock
from app.domain.enums import EvidenceKind, Role
from app.schemas.evidence import EvidenceListItem, EvidenceListResponse, EvidenceResponse
from app.services import evidence_service
from app.services.ownership import CustomerProfileMissingError, customer_for_user
from app.workflows.runner import WorkflowRunner

EVIDENCE_UNAVAILABLE_MESSAGE = "Evidence upload is not available right now."


def build_evidence_router() -> APIRouter:
    router = APIRouter()

    @router.get(
        "/tickets/{ticket_id}/evidence",
        operation_id="listEvidence",
        response_model=EvidenceListResponse,
        tags=["evidence"],
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def list_evidence(
        ticket_id: str,
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
    ) -> EvidenceListResponse:
        rows, total = evidence_service.list_customer_evidence(
            session, customer_id, ticket_id, limit, offset
        )
        return EvidenceListResponse(
            items=[
                EvidenceListItem(
                    id=row.id,
                    kind=EvidenceKind(row.kind),
                    original_name=row.original_name,
                    content_type=row.content_type,
                    size_bytes=row.size_bytes,
                    created_at=row.created_at,
                )
                for row in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.post(
        "/tickets/{ticket_id}/evidence",
        operation_id="uploadEvidence",
        response_model=EvidenceResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["evidence"],
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "multipart/form-data": {
                        "schema": {
                            "type": "object",
                            "required": ["file"],
                            "properties": {
                                "file": {"type": "string", "format": "binary"},
                                "kind": {
                                    "type": "string",
                                    "enum": ["photo"],
                                    "default": "photo",
                                },
                            },
                        }
                    }
                },
            }
        },
        responses={
            **openapi_error_responses(400, 401, 403, 404, 422, 500, 503),
        },
    )
    async def upload_evidence(
        ticket_id: str,
        request: Request,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
        current_user: User = Depends(require_customer),
        workflow_runner: WorkflowRunner | None = Depends(get_workflow_runner),
        settings: Settings = Depends(get_app_settings),
        clock: Clock = Depends(get_clock),
    ) -> EvidenceResponse:
        try:
            evidence = await evidence_service.upload_customer_photo(
                session,
                customer_id,
                ticket_id,
                settings.evidence_dir,
                request.headers.get("content-type"),
                request.headers.get("content-length"),
                request.stream(),
                clock,
            )
        except evidence_service.EvidenceUploadRejected as error:
            raise ApiError(status.HTTP_400_BAD_REQUEST, "INVALID_EVIDENCE", str(error)) from error
        except evidence_service.EvidencePolicyUnavailable as error:
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "EVIDENCE_UNAVAILABLE",
                EVIDENCE_UNAVAILABLE_MESSAGE,
            ) from error
        if workflow_runner is not None:
            await run_in_threadpool(
                workflow_runner.resume_waiting_for_ticket_in_new_session,
                customer_id=customer_id,
                authenticated_user_id=current_user.id,
                ticket_display_id=ticket_id,
                customer_reply=None,
            )
        return _evidence_response(evidence)

    @router.get(
        "/tickets/{ticket_id}/evidence/{evidence_id}",
        operation_id="downloadEvidence",
        response_class=StreamingResponse,
        tags=["evidence"],
        responses={
            200: {
                "content": {
                    "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                    "image/png": {"schema": {"type": "string", "format": "binary"}},
                }
            },
            **openapi_error_responses(401, 403, 404, 422, 500),
        },
    )
    def download_evidence(
        ticket_id: str,
        evidence_id: str,
        session: Session = Depends(get_db_session),
        current_user: User = Depends(get_current_user),
        settings: Settings = Depends(get_app_settings),
    ) -> StreamingResponse:
        if current_user.role == Role.CUSTOMER.value:
            try:
                customer_id = customer_for_user(session, current_user.id).id
            except CustomerProfileMissingError:
                raise ApiError(
                    status.HTTP_403_FORBIDDEN,
                    "FORBIDDEN",
                    "You do not have permission to perform this action.",
                ) from None
            download = evidence_service.open_customer_evidence(
                session, customer_id, ticket_id, evidence_id, settings.evidence_dir
            )
        elif current_user.role == Role.REVIEWER.value:
            download = evidence_service.open_reviewer_evidence(
                session, ticket_id, evidence_id, settings.evidence_dir
            )
        else:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "FORBIDDEN",
                "You do not have permission to perform this action.",
            )
        return StreamingResponse(
            _read_chunks(download.file_handle),
            media_type=download.evidence.content_type,
            headers={
                "Content-Disposition": 'inline; filename="evidence"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
                "Content-Length": str(download.evidence.size_bytes),
            },
        )

    return router


def _evidence_response(evidence: TicketEvidence) -> EvidenceResponse:
    return EvidenceResponse(
        id=evidence.id,
        kind="photo",
        original_name=evidence.original_name,
        content_type=evidence.content_type,  # type: ignore[arg-type]
        size_bytes=evidence.size_bytes,
        created_at=evidence.created_at,
    )


def _read_chunks(file_handle: BinaryIO) -> Iterator[bytes]:
    try:
        while True:
            chunk = file_handle.read(64 * 1024)
            if not chunk:
                break
            yield chunk
    finally:
        file_handle.close()
