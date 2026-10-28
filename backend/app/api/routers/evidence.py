"""Customer-only upload and download routes for ticket photo evidence."""

from collections.abc import Iterator
from typing import BinaryIO
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import (
    get_app_settings,
    get_clock,
    get_db_session,
    get_signed_in_customer_id,
    require_customer,
)
from app.api.errors import ApiError
from app.config import Settings
from app.db.models.models import TicketEvidence
from app.domain.clock import Clock
from app.schemas.evidence import EvidenceResponse
from app.services import evidence_service

EVIDENCE_UNAVAILABLE_MESSAGE = "Evidence upload is not available right now."


def build_evidence_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_customer)])

    @router.post(
        "/tickets/{ticket_id}/evidence",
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
            400: {"description": "The multipart photo upload was rejected."},
            404: {"description": "The ticket was not found."},
            503: {"description": EVIDENCE_UNAVAILABLE_MESSAGE},
        },
    )
    async def upload_evidence(
        ticket_id: str,
        request: Request,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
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
        return _evidence_response(evidence)

    @router.get(
        "/tickets/{ticket_id}/evidence/{evidence_id}",
        response_class=StreamingResponse,
        tags=["evidence"],
        responses={
            200: {
                "content": {
                    "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                    "image/png": {"schema": {"type": "string", "format": "binary"}},
                }
            },
            404: {"description": "The evidence was not found."},
        },
    )
    def download_evidence(
        ticket_id: str,
        evidence_id: str,
        session: Session = Depends(get_db_session),
        customer_id: UUID = Depends(get_signed_in_customer_id),
        settings: Settings = Depends(get_app_settings),
    ) -> StreamingResponse:
        download = evidence_service.open_customer_evidence(
            session, customer_id, ticket_id, evidence_id, settings.evidence_dir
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
