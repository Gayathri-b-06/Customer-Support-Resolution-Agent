"""Reviewer-facing read-only policy catalog operations."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.db.models.models import PolicyChunk, PolicyDocument
from app.db.repositories import policy_catalog_repository
from app.services.ownership import NotFoundError


@dataclass(frozen=True)
class PolicySectionView:
    section_ref: str
    content: str


@dataclass(frozen=True)
class PolicyDocumentView:
    document_key: str
    version: str
    category: str
    effective_from: datetime
    effective_to: datetime | None
    rule_params: dict[str, object]
    sections: tuple[PolicySectionView, ...] = ()


def list_policy_documents(session: Session) -> tuple[PolicyDocumentView, ...]:
    documents = policy_catalog_repository.list_policy_documents(session)
    return tuple(_document_view(document) for document in documents)


def get_policy_document(
    session: Session, document_key: str, version: str
) -> PolicyDocumentView:
    result = policy_catalog_repository.get_policy_document(session, document_key, version)
    if result is None:
        raise NotFoundError
    document, chunks = result
    return _document_view(document, chunks)


def _document_view(
    document: PolicyDocument, chunks: tuple[PolicyChunk, ...] = ()
) -> PolicyDocumentView:
    return PolicyDocumentView(
        document_key=document.document_key,
        version=document.version,
        category=document.category,
        effective_from=document.effective_from,
        effective_to=document.effective_to,
        rule_params=dict(document.rule_params),
        sections=tuple(
            PolicySectionView(section_ref=chunk.section_ref, content=chunk.content)
            for chunk in chunks
        ),
    )
