"""Public reviewer policy catalog response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.domain.enums import ComplaintCategory


class PolicyDocumentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_key: str
    version: str
    category: ComplaintCategory
    effective_from: datetime
    effective_to: datetime | None
    rule_params: dict[str, object]


class PolicySectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_ref: str
    content: str


class PolicyDocumentDetail(PolicyDocumentSummary):
    sections: list[PolicySectionResponse]
