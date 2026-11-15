"""Replaceable database, authentication, and role dependencies for API routes."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import Cookie, Depends, Request, status
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.config import Settings, get_settings
from app.db.models.models import User
from app.db.repositories import user_repository
from app.db.session import get_database_engine
from app.domain.clock import Clock, SystemClock
from app.domain.enums import Role
from app.services.auth_service import AUTH_COOKIE_NAME, InvalidAuthTokenError, decode_access_token
from app.services.ownership import CustomerProfileMissingError, customer_for_user

if TYPE_CHECKING:
    from app.workflows.runner import WorkflowRunner


@lru_cache(maxsize=1)
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_database_engine(), expire_on_commit=False)


def get_db_session() -> Iterator[Session]:
    """Yield a session from the settings-backed engine; tests can override this dependency."""
    session = _session_factory()()
    try:
        yield session
    finally:
        session.close()


def get_app_settings() -> Settings:
    return get_settings()


def get_clock() -> Clock:
    """Provide the system clock; tests can replace it with a fixed clock."""
    return SystemClock()


def get_workflow_runner(request: Request) -> WorkflowRunner | None:
    """Read the injected workflow runner without importing node composition here."""
    return getattr(request.app.state, "workflow_runner", None)


def get_current_user(
    session: Session = Depends(get_db_session),
    token: str | None = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    settings: Settings = Depends(get_app_settings),
) -> User:
    if token is None:
        raise _authentication_required()
    try:
        user_id: UUID = decode_access_token(token, settings)
    except InvalidAuthTokenError:
        raise _authentication_required() from None
    user = user_repository.get_by_id(session, user_id)
    if user is None:
        raise _authentication_required()
    return user


def require_customer(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != Role.CUSTOMER.value:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "FORBIDDEN",
            "You do not have permission to perform this action.",
        )
    return current_user


def require_reviewer(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != Role.REVIEWER.value:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "FORBIDDEN",
            "You do not have permission to perform this action.",
        )
    return current_user


def get_signed_in_customer_id(
    current_user: User = Depends(require_customer),
    session: Session = Depends(get_db_session),
) -> UUID:
    try:
        return customer_for_user(session, current_user.id).id
    except CustomerProfileMissingError:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "FORBIDDEN",
            "You do not have permission to perform this action.",
        ) from None


def _authentication_required() -> ApiError:
    return ApiError(
        status.HTTP_401_UNAUTHORIZED,
        "AUTHENTICATION_REQUIRED",
        "Authentication is required.",
    )
