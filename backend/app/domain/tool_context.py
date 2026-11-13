"""Code-created identity and ticket facts shared with one tool invocation set."""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.domain.enums import ComplaintCategory


@dataclass(frozen=True)
class ToolRunContext:
    """Freeze verified identifiers and policy selectors for one workflow run."""

    user_id: UUID
    customer_id: UUID
    ticket_id: UUID
    order_id: UUID
    policy_date: date
    category: ComplaintCategory
