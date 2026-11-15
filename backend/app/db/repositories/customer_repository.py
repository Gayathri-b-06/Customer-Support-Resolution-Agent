"""Read customer profiles associated with authenticated users."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import Customer


def get_by_user_id(session: Session, user_id: UUID) -> Customer | None:
    return session.scalar(select(Customer).where(Customer.user_id == user_id))


def get_by_id(session: Session, customer_id: UUID) -> Customer | None:
    return session.get(Customer, customer_id)
