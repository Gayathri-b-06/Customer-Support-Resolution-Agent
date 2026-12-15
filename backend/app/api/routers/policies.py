"""Reviewer-only read routes for policy documents and their sections."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_reviewer
from app.api.errors import openapi_error_responses
from app.schemas.policies import (
    PolicyDocumentDetail,
    PolicyDocumentSummary,
    PolicySectionResponse,
)
from app.services import policy_catalog_service


def build_policies_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_reviewer)])

    @router.get(
        "/policies",
        operation_id="listPolicies",
        response_model=list[PolicyDocumentSummary],
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 422, 500),
    )
    def list_policies(session: Session = Depends(get_db_session)) -> list[PolicyDocumentSummary]:
        return [
            PolicyDocumentSummary(
                document_key=policy.document_key,
                version=policy.version,
                category=policy.category,  # type: ignore[arg-type]
                effective_from=policy.effective_from,
                effective_to=policy.effective_to,
                rule_params=policy.rule_params,
            )
            for policy in policy_catalog_service.list_policy_documents(session)
        ]

    @router.get(
        "/policies/{document_key}/{version}",
        operation_id="getPolicy",
        response_model=PolicyDocumentDetail,
        tags=["reviewer"],
        responses=openapi_error_responses(401, 403, 404, 422, 500),
    )
    def get_policy(
        document_key: str,
        version: str,
        session: Session = Depends(get_db_session),
    ) -> PolicyDocumentDetail:
        policy = policy_catalog_service.get_policy_document(session, document_key, version)
        return PolicyDocumentDetail(
            document_key=policy.document_key,
            version=policy.version,
            category=policy.category,  # type: ignore[arg-type]
            effective_from=policy.effective_from,
            effective_to=policy.effective_to,
            rule_params=policy.rule_params,
            sections=[
                PolicySectionResponse(section_ref=section.section_ref, content=section.content)
                for section in policy.sections
            ],
        )

    return router
