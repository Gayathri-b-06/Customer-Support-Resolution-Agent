"""Password helpers shared by seed data now and the authentication service later."""

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a password so neither seed data nor later users store it as plain text."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return false for an invalid hash or password without revealing which was wrong."""
    try:
        return _password_hasher.verify(password_hash, password)
    except VerificationError:
        return False
