"""Read policy catalog records without exposing retrieval internals at the API layer."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import PolicyChunk, PolicyDocument


def list_policy_documents(session: Session) -> tuple[PolicyDocument, ...]:
    statement = select(PolicyDocument).order_by(
        PolicyDocument.document_key.asc(), PolicyDocument.version.asc()
    )
    return tuple(session.scalars(statement))


def get_policy_document(
    session: Session, document_key: str, version: str
) -> tuple[PolicyDocument, tuple[PolicyChunk, ...]] | None:
    document = session.scalar(
        select(PolicyDocument).where(
            PolicyDocument.document_key == document_key,
            PolicyDocument.version == version,
        )
    )
    if document is None:
        return None

    chunks = tuple(
        session.scalars(
            select(PolicyChunk)
            .where(PolicyChunk.document_id == document.id)
            .order_by(PolicyChunk.section_ref.asc(), PolicyChunk.id.asc())
        )
    )
    return document, chunks
