"""Guarded PostgreSQL tests for login, session cookies, and role dependencies."""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Protocol, cast
from uuid import UUID

import jwt
import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from httpx import Response as HttpxResponse
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db_session, require_customer, require_reviewer
from app.config import Settings
from app.db.models.models import Approval, Customer, TicketNote, User
from app.domain.enums import Role
from app.services import auth_service
from app.services.auth_service import AUTH_COOKIE_NAME
from scripts.seed_data import seed_data
from tests.app_support import build_test_app

pytestmark = pytest.mark.integration

FIXED_REFERENCE = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
TEST_SECRET = "P1-8-synthetic-test-secret-" + "z" * 48
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@localhost:5432/auth_test"
CUSTOMER_EMAIL = "ananya.customer@example.test"
CUSTOMER_PASSWORD = "FakeCustomerOne!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"


@pytest.fixture
def seeded_auth_engine(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_REFERENCE)
    return migrated_engine


def _test_settings(*, secure: bool = False) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(UNUSED_DATABASE_URL),
        test_database_url=SecretStr(UNUSED_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=secure,
        evidence_dir=Path("synthetic-evidence"),
        payment_service_url="http://localhost:8100/payments",
        shipping_service_url="http://localhost:8100/shipping",
        ticketing_service_url="http://localhost:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _role_test_router() -> APIRouter:
    router = APIRouter(prefix="/_test/roles")

    @router.get("/customer")
    def customer_only(user: User = Depends(require_customer)) -> dict[str, str]:
        return {"role": user.role}

    @router.get("/reviewer")
    def reviewer_only(user: User = Depends(require_reviewer)) -> dict[str, str]:
        return {"role": user.role}

    return router


def _client(engine: Engine, *, secure: bool = False) -> TestClient:
    app = build_test_app()
    app.include_router(_role_test_router())

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = lambda: _test_settings(secure=secure)
    return TestClient(app)


@pytest.fixture
def auth_client(seeded_auth_engine: Engine) -> Generator[TestClient, None, None]:
    with _client(seeded_auth_engine) as client:
        yield client


def _login(client: TestClient, email: str, password: str) -> HttpxResponse:
    return cast(
        HttpxResponse,
        client.post("/auth/login", json={"email": email, "password": password}),
    )


def _signed_token(
    user_id: UUID,
    *,
    claims: dict[str, object] | None = None,
    secret: str = TEST_SECRET,
    algorithm: str = "HS256",
) -> str:
    now = int(datetime.now(UTC).timestamp())
    payload: dict[str, object] = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + 3600,
    }
    if claims is not None:
        payload.update(claims)
    return jwt.encode(payload, secret, algorithm=algorithm)


def _token_response(client: TestClient, token: str) -> HttpxResponse:
    client.cookies.set(AUTH_COOKIE_NAME, token)
    return cast(HttpxResponse, client.get("/auth/me"))


class _ResponseLike(Protocol):
    def json(self) -> object: ...


def _error(response: _ResponseLike) -> dict[str, object]:
    body = response.json()
    assert isinstance(body, dict)
    error = body.get("error")
    assert isinstance(error, dict)
    return cast(dict[str, object], error)


@pytest.mark.parametrize(
    ("email", "password", "role"),
    [
        (CUSTOMER_EMAIL, CUSTOMER_PASSWORD, Role.CUSTOMER.value),
        (REVIEWER_EMAIL, REVIEWER_PASSWORD, Role.REVIEWER.value),
    ],
)
def test_login_succeeds_for_each_seeded_role_and_returns_only_public_fields(
    auth_client: TestClient, email: str, password: str, role: str
) -> None:
    response = _login(auth_client, email, password)

    assert response.status_code == 200
    assert set(response.json()) == {"id", "display_name", "role"}
    assert response.json()["role"] == role
    assert "password" not in response.text.casefold()
    assert "hash" not in response.text.casefold()
    assert response.cookies.get(AUTH_COOKIE_NAME)


def test_wrong_password_and_unknown_email_have_identical_errors(auth_client: TestClient) -> None:
    wrong_password = _login(auth_client, CUSTOMER_EMAIL, "wrong-password")
    unknown_email = _login(auth_client, "unknown@example.test", "wrong-password")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert _error(wrong_password) == {
        "code": "INVALID_CREDENTIALS",
        "message": "Invalid email or password",
    }


def test_unknown_email_runs_dummy_argon2_verification(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    original_verify = auth_service.verify_password

    def spy(password: str, password_hash: str) -> bool:
        calls.append(password_hash)
        return original_verify(password, password_hash)

    monkeypatch.setattr(auth_service, "verify_password", spy)
    response = _login(auth_client, "unknown@example.test", "synthetic-password")

    assert response.status_code == 401
    assert calls == [auth_service._DUMMY_PASSWORD_HASH]


def test_login_logs_do_not_contain_email_password_or_hash(
    seeded_auth_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with Session(seeded_auth_engine) as session:
        user = session.scalar(select(User).where(User.email == CUSTOMER_EMAIL))
        assert user is not None
        stored_hash = user.password_hash
    with _client(seeded_auth_engine) as client, caplog.at_level(logging.DEBUG):
        _login(client, CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
        _login(client, CUSTOMER_EMAIL, "wrong-password")
        _login(client, "unknown@example.test", "unknown-password")
    for sensitive_value in (
        CUSTOMER_EMAIL,
        "unknown@example.test",
        CUSTOMER_PASSWORD,
        "wrong-password",
        "unknown-password",
        stored_hash,
    ):
        assert sensitive_value not in caplog.text


@pytest.mark.parametrize("secure", [False, True])
def test_login_cookie_flags_match_secure_setting(
    seeded_auth_engine: Engine, secure: bool
) -> None:
    with _client(seeded_auth_engine, secure=secure) as client:
        response = _login(client, CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
    cookie_header = response.headers["set-cookie"]
    parsed = SimpleCookie()
    parsed.load(cookie_header)
    cookie = parsed[AUTH_COOKIE_NAME]

    assert cookie["httponly"]
    assert cookie["samesite"].casefold() == "lax"
    assert cookie["path"] == "/"
    assert cookie["secure"] == (True if secure else "")
    assert cookie["max-age"] == "3600"


def test_me_returns_public_user_with_cookie_and_401_without_one(auth_client: TestClient) -> None:
    signed_in = _login(auth_client, CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
    me = auth_client.get("/auth/me")
    auth_client.cookies.clear()
    signed_out = auth_client.get("/auth/me")

    assert me.status_code == 200
    assert me.json() == signed_in.json()
    assert signed_out.status_code == 401
    assert _error(signed_out)["code"] == "AUTHENTICATION_REQUIRED"


def test_expired_token_is_rejected(auth_client: TestClient) -> None:
    expired = _signed_token(
        UUID("00000000-0000-0000-0000-000000000001"),
        claims={"iat": 1, "exp": 2},
    )
    response = _token_response(auth_client, expired)
    assert response.status_code == 401


def test_tampered_token_is_rejected(auth_client: TestClient) -> None:
    token = _signed_token(UUID("00000000-0000-0000-0000-000000000001"))
    header, payload, signature = token.split(".")
    replacement = "A" if signature[0] != "A" else "B"
    response = _token_response(auth_client, f"{header}.{payload}.{replacement}{signature[1:]}")
    assert response.status_code == 401


def test_token_signed_with_another_secret_is_rejected(auth_client: TestClient) -> None:
    token = _signed_token(
        UUID("00000000-0000-0000-0000-000000000001"),
        secret="another-synthetic-secret-" + "x" * 48,
    )
    response = _token_response(auth_client, token)
    assert response.status_code == 401


def _unsigned_token(user_id: UUID) -> str:
    def segment(value: dict[str, object]) -> str:
        encoded = base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode())
        return encoded.rstrip(b"=").decode()

    now = int(datetime.now(UTC).timestamp())
    header = segment({"alg": "none", "typ": "JWT"})
    payload = segment({"sub": str(user_id), "iat": now, "exp": now + 3600})
    return f"{header}.{payload}."


@pytest.mark.parametrize("algorithm", ["HS384", "HS512", "none"])
def test_every_non_hs256_algorithm_is_rejected(auth_client: TestClient, algorithm: str) -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000001")
    token = _unsigned_token(user_id) if algorithm == "none" else _signed_token(
        user_id, algorithm=algorithm
    )
    response = _token_response(auth_client, token)
    assert response.status_code == 401


@pytest.mark.parametrize("missing_claim", ["exp", "sub", "iat"])
def test_token_requires_expiry_subject_and_issued_at(
    auth_client: TestClient, missing_claim: str
) -> None:
    claims: dict[str, object] = {}
    if missing_claim != "exp":
        claims["exp"] = int(datetime.now(UTC).timestamp()) + 3600
    if missing_claim != "sub":
        claims["sub"] = "00000000-0000-0000-0000-000000000001"
    if missing_claim != "iat":
        claims["iat"] = int(datetime.now(UTC).timestamp())
    token = jwt.encode(claims, TEST_SECRET, algorithm="HS256")
    response = _token_response(auth_client, token)
    assert response.status_code == 401


def test_token_rejects_subject_that_is_not_a_uuid(auth_client: TestClient) -> None:
    token = _signed_token(
        UUID("00000000-0000-0000-0000-000000000001"),
        claims={"sub": "not-a-user-id"},
    )
    response = _token_response(auth_client, token)
    assert response.status_code == 401


def test_token_contains_no_role_claim(auth_client: TestClient) -> None:
    response = _login(auth_client, CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
    token = response.cookies[AUTH_COOKIE_NAME]
    claims = jwt.decode(token, TEST_SECRET, algorithms=["HS256"])
    assert set(claims) == {"sub", "iat", "exp"}


def test_deleted_reviewer_user_is_rejected_after_login(seeded_auth_engine: Engine) -> None:
    with _client(seeded_auth_engine) as client:
        login = _login(client, REVIEWER_EMAIL, REVIEWER_PASSWORD)
        assert login.status_code == 200
        user_id = UUID(login.json()["id"])
        with Session(seeded_auth_engine) as session:
            reviewer = session.get(User, user_id)
            assert reviewer is not None
            assert session.scalar(select(Customer.id).where(Customer.user_id == user_id)) is None
            approval = session.scalar(select(Approval.id).where(Approval.reviewer_id == user_id))
            note = session.scalar(select(TicketNote.id).where(TicketNote.author_id == user_id))
            assert approval is None
            assert note is None
            session.delete(reviewer)
            session.commit()
        response = client.get("/auth/me")
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("email", "password", "allowed_path", "blocked_path", "role"),
    [
        (
            CUSTOMER_EMAIL,
            CUSTOMER_PASSWORD,
            "/_test/roles/customer",
            "/_test/roles/reviewer",
            "customer",
        ),
        (
            REVIEWER_EMAIL,
            REVIEWER_PASSWORD,
            "/_test/roles/reviewer",
            "/_test/roles/customer",
            "reviewer",
        ),
    ],
)
def test_role_guards_allow_matching_role_and_forbid_the_other(
    auth_client: TestClient,
    email: str,
    password: str,
    allowed_path: str,
    blocked_path: str,
    role: str,
) -> None:
    assert auth_client.get("/_test/roles/customer").status_code == 401
    assert auth_client.get("/_test/roles/reviewer").status_code == 401
    assert _login(auth_client, email, password).status_code == 200
    allowed = auth_client.get(allowed_path)
    blocked = auth_client.get(blocked_path)

    assert allowed.status_code == 200
    assert allowed.json() == {"role": role}
    assert blocked.status_code == 403
    assert _error(blocked)["code"] == "FORBIDDEN"


def test_database_role_change_takes_effect_on_next_request(
    seeded_auth_engine: Engine,
) -> None:
    with _client(seeded_auth_engine) as client:
        login = _login(client, CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
        assert login.status_code == 200
        user_id = UUID(login.json()["id"])
        assert client.get("/_test/roles/customer").status_code == 200
        with Session(seeded_auth_engine) as session:
            user = session.get(User, user_id)
            assert user is not None
            user.role = Role.REVIEWER.value
            session.commit()
        assert client.get("/_test/roles/reviewer").status_code == 200
        assert client.get("/_test/roles/customer").status_code == 403


def test_logout_clears_cookie_even_if_the_token_is_expired(auth_client: TestClient) -> None:
    expired = _signed_token(
        UUID("00000000-0000-0000-0000-000000000001"),
        claims={"iat": 1, "exp": 2},
    )
    auth_client.cookies.set(AUTH_COOKIE_NAME, expired)
    response = auth_client.post("/auth/logout")
    parsed = SimpleCookie()
    parsed.load(response.headers["set-cookie"])
    cookie = parsed[AUTH_COOKIE_NAME]

    assert response.status_code == 204
    assert cookie["max-age"] == "0"
    assert cookie["path"] == "/"
    assert cookie["httponly"]


def test_real_app_does_not_register_test_only_role_routes() -> None:
    route_paths = {getattr(route, "path", "") for route in build_test_app().routes}
    assert "/_test/roles/customer" not in route_paths
    assert "/_test/roles/reviewer" not in route_paths
