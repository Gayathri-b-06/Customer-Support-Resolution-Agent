"""Password verification and signed authentication-token helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models.models import User
from app.db.repositories import user_repository

_password_hasher = PasswordHasher()
_DUMMY_PASSWORD_HASH = _password_hasher.hash("dummy-login-password-never-used")
AUTH_COOKIE_NAME = "auth_token"
JWT_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    """Hash a password so neither seed data nor later users store it as plain text."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return false for an invalid hash or password without revealing which was wrong."""
    try:
        return _password_hasher.verify(password_hash, password)
    except VerificationError:
        return False


def authenticate_user(session: Session, email: str, password: str) -> User | None:
    """Verify known accounts normally and unknown emails against a dummy Argon2 hash."""
    user = user_repository.get_by_email(session, email)
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_is_valid = verify_password(password, password_hash)
    if user is None or not password_is_valid:
        return None
    return user


class InvalidAuthTokenError(ValueError):
    """The token is malformed, expired, incorrectly signed, or has invalid claims."""


def create_access_token(user_id: UUID, settings: Settings) -> str:
    """Create a short-lived HS256 token with only the required identity claims."""
    issued_at = datetime.now(UTC)
    expires_at = issued_at + timedelta(minutes=settings.jwt_expiry_minutes)
    claims = {
        "sub": str(user_id),
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(
        claims,
        settings.jwt_secret.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )


def decode_access_token(token: str, settings: Settings) -> UUID:
    """Verify signature, fixed algorithm, required time claims, and UUID subject."""
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub", "iat"]},
        )
    except jwt.InvalidTokenError as error:
        raise InvalidAuthTokenError("invalid authentication token") from error

    subject: object = claims.get("sub")
    if not isinstance(subject, str):
        raise InvalidAuthTokenError("invalid authentication token")
    try:
        return UUID(subject)
    except ValueError as error:
        raise InvalidAuthTokenError("invalid authentication token") from error
