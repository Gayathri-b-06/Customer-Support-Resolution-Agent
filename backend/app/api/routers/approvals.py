"""Reviewer-only queue, detail, decision and note routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_clock, get_db_session, get_workflow_runner, require_reviewer
from app.api.errors import ApiError, openapi_error_responses
from app.db.models.models import User
from app.domain.clock import Clock
from app.domain.enums import NoteKind, ReasonCode, ReviewerDecision
from app.schemas.reviewer import (
    ApprovalReviewResponse,
    EscalationReviewResponse,
    ReviewerDecisionRequest,
    ReviewerDecisionResponse,
    ReviewerFlag,
    ReviewerNoteCreateRequest,
    ReviewerNoteCreateResponse,
    ReviewerNoteResponse,
    ReviewerQueueItem,
    ReviewerQueueResponse,
    ReviewEvidence,
    ReviewMessage,
    ReviewReturn,
)
from app.services import approval_service, reviewer_service
from app.services.approval_service import (
    ApprovalAlreadyDecidedError,
    ApprovalFactsChangedError,
    ApprovalForbiddenError,
    ApprovalNotFoundError,
    ApprovalReasonRequiredError,
    ApprovalRunNotResumableError,
)
from app.services.ownership import NotFoundError
from app.services.proposal_service import ProposalHashMismatchError
from app.services.reviewer_service import (
    ReviewerNoteInvalidError,
    ReviewerServiceError,
    ReviewerTicketConflictError,
)
from app.workflows.runner import RunNotResumableError, WorkflowRunner


def build_approvals_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_reviewer)])

    @router.get(
        "/approvals",
        operation_id="listApprovals",
        response_model=ReviewerQueueResponse,
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 422, 500),
    )
    def list_approvals(
        tab: str = Query(default="pending", pattern="^(pending|in_progress|completed|rejected)$"),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        session: Session = Depends(get_db_session),
    ) -> ReviewerQueueResponse:
        entries, total = reviewer_service.list_review_queue(session, tab, limit, offset)
        return ReviewerQueueResponse(
            tab=tab,  # type: ignore[arg-type]
            items=[
                ReviewerQueueItem(
                    item_type=entry.item_type,  # type: ignore[arg-type]
                    id=entry.id,
                    ticket_id=entry.ticket_id,
                    category=entry.category,  # type: ignore[arg-type]
                    ticket_status=entry.ticket_status,  # type: ignore[arg-type]
                    summary=entry.summary,
                    order_id=entry.order_id,
                    created_at=entry.created_at,
                    amount_minor=entry.amount_minor,
                    currency=entry.currency,
                    approval_status=entry.approval_status,
                    refund_status=entry.refund_status,
                    expires_at=entry.expires_at,
                    flags=_flags(
                        entry.expired_before,
                        entry.refund_status,
                        entry.reason_code,
                        escalated=entry.item_type == "escalation",
                    ),
                )
                for entry in entries
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.get(
        "/approvals/{approval_id}",
        operation_id="getApproval",
        response_model=ApprovalReviewResponse,
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def get_approval(
        approval_id: UUID,
        session: Session = Depends(get_db_session),
    ) -> ApprovalReviewResponse:
        detail = reviewer_service.get_approval_detail(session, approval_id)
        return ApprovalReviewResponse(
            approval_id=detail.approval_id,
            ticket_id=detail.ticket_id,
            customer_name=detail.customer_name,
            category=detail.category,  # type: ignore[arg-type]
            ticket_status=detail.ticket_status,  # type: ignore[arg-type]
            order_id=detail.order_id,
            order_status=detail.order_status,
            shipment_status=detail.shipment_status,
            order_verified=detail.order_verified,
            amount_minor=detail.amount_minor,
            currency=detail.currency,
            action_type=detail.action_type,
            reason=detail.reason,
            evidence_refs=list(detail.evidence_refs),
            policy_refs=list(detail.policy_refs),
            missing_information=list(detail.missing_information),
            policy_version=detail.policy_version,
            returns=[ReviewReturn(**item.__dict__) for item in detail.returns],
            approval_status=detail.approval_status,
            expires_at=detail.expires_at,
            decided_by_name=detail.decided_by_name,
            decided_at=detail.decided_at,
            refund_status=detail.refund_status,
            flags=_flags(
                detail.expired_before,
                detail.refund_status,
                detail.reason_code,
                escalated=detail.ticket_status == "escalated",
            ),
            evidence=[ReviewEvidence(**item.__dict__) for item in detail.evidence],
            messages=[ReviewMessage(**item.__dict__) for item in detail.messages],
            notes=[_note_response(item) for item in detail.notes],
        )

    @router.get(
        "/tickets/{ticket_id}/review",
        operation_id="getEscalationReview",
        response_model=EscalationReviewResponse,
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def get_escalation_review(
        ticket_id: str,
        session: Session = Depends(get_db_session),
    ) -> EscalationReviewResponse:
        detail = reviewer_service.get_escalation_detail(session, ticket_id)
        return EscalationReviewResponse(
            ticket_id=detail.ticket_id,
            customer_name=detail.customer_name,
            category=detail.category,  # type: ignore[arg-type]
            ticket_status=detail.ticket_status,  # type: ignore[arg-type]
            summary=detail.summary,
            order_id=detail.order_id,
            reason_code=detail.reason_code,
            notes=[_note_response(item) for item in detail.notes],
            evidence=[ReviewEvidence(**item.__dict__) for item in detail.evidence],
            messages=[ReviewMessage(**item.__dict__) for item in detail.messages],
        )

    @router.post(
        "/approvals/{approval_id}/decision",
        operation_id="decideApproval",
        response_model=ReviewerDecisionResponse,
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 404, 409, 422, 500, 503),
    )
    def decide(
        approval_id: UUID,
        decision_request: ReviewerDecisionRequest,
        session: Session = Depends(get_db_session),
        reviewer: User = Depends(require_reviewer),
        clock: Clock = Depends(get_clock),
        workflow_runner: WorkflowRunner | None = Depends(get_workflow_runner),
    ) -> ReviewerDecisionResponse:
        if decision_request.decision is ReviewerDecision.APPROVE and workflow_runner is None:
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "WORKFLOW_UNAVAILABLE",
                "The approval workflow is not available right now.",
            )
        try:
            result = approval_service.decide_approval(
                session,
                approval_id,
                reviewer.id,
                decision_request.decision,
                decision_request.reason,
                clock,
            )
        except ApprovalForbiddenError as error:
            raise ApiError(
                status.HTTP_403_FORBIDDEN, error.code, "You cannot decide this approval."
            ) from None
        except ApprovalNotFoundError:
            raise NotFoundError from None
        except (
            ApprovalAlreadyDecidedError,
            ApprovalFactsChangedError,
            ProposalHashMismatchError,
        ) as error:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                error.code,
                "This approval is no longer available for that decision.",
            ) from None
        except ApprovalReasonRequiredError as error:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                error.code,
                "A reason is required to reject an approval.",
            ) from None
        if result.outcome not in {"approved", "rejected"}:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "APPROVAL_EXPIRED",
                "This approval expired; a new review is pending.",
            )
        if result.decision is None:
            raise ApiError(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "INTERNAL_ERROR",
                "The saved decision could not be returned.",
            )
        if result.outcome == "approved" and workflow_runner is not None:
            try:
                workflow_runner.resume_after_approval(session, approval_id=approval_id)
            except (RunNotResumableError, ApprovalRunNotResumableError):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "APPROVAL_RUN_UNAVAILABLE",
                    "The saved decision could not continue its review run.",
                ) from None
        return ReviewerDecisionResponse(
            approval_id=result.approval_id,
            decision=result.decision,
            status=result.outcome,  # type: ignore[arg-type]
            reason=result.reason,
        )

    @router.post(
        "/tickets/{ticket_id}/notes",
        operation_id="createReviewerNote",
        response_model=ReviewerNoteCreateResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 404, 409, 422, 500),
    )
    def create_note(
        ticket_id: str,
        request: ReviewerNoteCreateRequest,
        session: Session = Depends(get_db_session),
        reviewer: User = Depends(require_reviewer),
        clock: Clock = Depends(get_clock),
    ) -> ReviewerNoteCreateResponse:
        try:
            note = reviewer_service.add_reviewer_note(
                session, ticket_id, reviewer.id, NoteKind(request.kind), request.body, clock
            )
        except ReviewerTicketConflictError as error:
            raise ApiError(status.HTTP_409_CONFLICT, "TICKET_NOT_ESCALATED", str(error)) from None
        except ReviewerNoteInvalidError:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "INVALID_NOTE", "The note is invalid."
            ) from None
        except ReviewerServiceError:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "INVALID_NOTE", "The note is invalid."
            ) from None
        return ReviewerNoteCreateResponse(
            id=note.id,
            kind=note.kind,
            body=note.body,
            created_at=note.created_at,
            ticket_id=ticket_id,
        )

    return router


def _flags(
    expired: bool,
    refund_status: str | None,
    reason_code: ReasonCode | None,
    *,
    escalated: bool = False,
) -> list[ReviewerFlag]:
    flags: list[ReviewerFlag] = []
    if expired:
        flags.append(ReviewerFlag(code="Expired"))
    if refund_status in {"unknown", "pending_reconciliation"}:
        flags.append(ReviewerFlag(code="Reconciling"))
    if refund_status == "failed":
        flags.append(ReviewerFlag(code="Failed"))
    if escalated:
        flags.append(ReviewerFlag(code="Escalated", reason_code=reason_code))
    return flags


def _note_response(note: reviewer_service.ReviewerNote) -> ReviewerNoteResponse:
    return ReviewerNoteResponse(
        id=note.id,
        kind=note.kind,
        body=note.body,
        created_at=note.created_at,
    )
